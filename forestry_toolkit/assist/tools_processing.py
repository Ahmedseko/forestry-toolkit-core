"""Tools that find and run Processing algorithms: those of Forestry Toolkit and a reviewed part of QGIS and GDAL."""
import re
import time
from itertools import count

from qgis.core import (Qgis, QgsApplication, QgsMapLayer, QgsProcessingAlgRunnerTask, QgsProcessingContext,
                       QgsProcessingFeedback, QgsProcessingOutputLayerDefinition, QgsProcessingUtils, QgsProject)

from ..i18n import tr
from . import methods, policy
from .gateway import tool
from .policy import Refused
from .tools_layers import plain

ALGORITHM = {"type": "string", "maxLength": 100, "description": "Algorithm id, for example forestry:treedetection."}
RUN = {"type": "string", "maxLength": 20, "description": "Run id from processing_run."}


def find(name):
    algorithm = QgsApplication.processingRegistry().algorithmById(name)
    if algorithm is None:
        raise Refused(f"There is no algorithm '{name}'. Search with processing_search.")
    return algorithm


def _text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]*>", " ", html or "")).strip()


def _short(text, limit):
    """Cut at the last sentence that fits."""
    if len(text) <= limit:
        return text
    cut = text[:limit]
    return cut[:cut.rfind(". ") + 1] or cut + " …"


def _line(algorithm):
    return {"id": algorithm.id(), "name": algorithm.displayName(), "group": algorithm.group()}


@tool("forestry_tools", "info", "list the forestry tools",
      "All analysis tools of Forestry Toolkit by topic: tree detection, plantation rows, inventory, land clearing and "
      "change, fire hotspots, biomass and carbon, terrain and streams, drone missions, roads, data checks. Without a "
      "topic: ids and names. With a topic: also what each does. Run one with processing_run after reading its "
      "parameters with processing_algorithm_info.",
      {"topic": {"type": "string", "maxLength": 40, "description": "Topic id, for example trees or fire."}})
def forestry_tools(call, topic=""):
    provider = QgsApplication.processingRegistry().providerById("forestry")
    groups = {}
    for a in provider.algorithms() if provider else ():
        if topic in ("", a.groupId()) and not policy.algorithm_problem(a):
            if not topic:
                groups.setdefault(a.groupId(), {})[a.id()] = a.displayName()
            else:
                about = re.split(r"(?<=[.!?]) ", _text(_about(a)))[0][:300]
                groups.setdefault(a.groupId(), []).append({"id": a.id(), "name": a.displayName(), "about": about})
    if not groups:
        known = sorted({a.groupId() for a in provider.algorithms()}) if provider else []
        raise Refused(f"There is no such topic. The topics are: {', '.join(known)}. Leave topic out to see all.")
    return {"topics": groups}


def _about(algorithm):
    """Our algorithms put a summary for the screen before the description; a client gets the description only."""
    return getattr(algorithm, "details", algorithm.shortHelpString)()


@tool("processing_search", "info", "search the analysis tools",
      "Find algorithms by words in their name, id, group or tags. Only algorithms that an AI client may run are listed.",
      {"query": {"type": "string", "maxLength": 200}, "limit": {"type": "integer", "minimum": 1, "maximum": 100}},
      ["query"])
def processing_search(call, query, limit=25):
    words, found = query.lower().split(), []
    for a in QgsApplication.processingRegistry().algorithms():
        name = f"{a.displayName()} {a.id()}".lower()
        text = f"{name} {a.group()} {' '.join(a.tags())}".lower()
        if words and all(w in text for w in words) and not policy.algorithm_problem(a):
            found.append((-sum(w in name for w in words), a.id()[:8] != "forestry", a.displayName(), a))
    found.sort(key=lambda x: x[:3])
    return {"algorithms": [_line(a) for *_, a in found[:limit]], "total": len(found)}


@tool("processing_algorithm_info", "info", "read the parameters of an analysis tool",
      "Description, parameters and outputs of one algorithm, and whether an AI client may run it.",
      {"algorithm": ALGORITHM}, ["algorithm"])
def processing_algorithm_info(call, algorithm):
    a, locked = find(algorithm), getattr(find(algorithm), "LOCKED", ())
    problem, parameters = policy.algorithm_problem(a), []
    if not problem and call.gateway.grants.run_verdict(call.who, "write", "processing_run", a.id()) == "deny":
        problem = "The user's settings do not allow running it: read only mode, or running is switched off."
    for p in a.parameterDefinitions():
        if p.flags() & Qgis.ProcessingParameterFlag.Hidden or p.name() in locked:
            continue
        entry = {"name": p.name(), "about": p.description(), "type": p.type()}
        if p.flags() & Qgis.ProcessingParameterFlag.Optional:  # left out when required, to send less
            entry["optional"] = True
        if p.help():
            entry["help"] = _short(p.help(), 300)
        if p.defaultValue() is not None and p.type() not in policy.OUTPUTS:
            entry["default"] = plain(p.defaultValue())
        if p.type() == "enum":
            entry["options"] = dict(enumerate(p.options()))
        if p.type() in ("number", "distance", "area"):
            entry.update({k: v for k, v in (("minimum", p.minimum()), ("maximum", p.maximum())) if abs(v) < 1e300})
        if hasattr(p, "parentLayerParameterName") and p.parentLayerParameterName():
            entry["layer_parameter"] = p.parentLayerParameterName()
        if p.type() in policy.OUTPUTS:
            entry["note"] = "leave out for a temporary layer, or give a new file name in the output folder"
        parameters.append(entry)
    return {**_line(a), "about": _short(_text(_about(a)), 800), "allowed": not problem, "reason": problem,
            "parameters": parameters, "outputs": [{"name": o.name(), "about": o.description()}
                                                  for o in a.outputDefinitions()]}


class _Log(QgsProcessingFeedback):
    """Collects the messages of a run. They arrive in the thread of the algorithm."""

    def __init__(self, run):
        super().__init__(False)
        self.run = run
        self.progressChanged.connect(self._progress)

    def _progress(self, percent):
        self.run.percent = percent

    def _add(self, text):
        self.run.log.append(str(text)[:1000])
        del self.run.log[:-200]

    def setProgressText(self, text):  # noqa: N802
        self.run.message = text

    def pushInfo(self, text):  # noqa: N802
        self._add(text)

    def pushWarning(self, text):  # noqa: N802
        self._add(f"Warning: {text}")

    def reportError(self, text, fatalError=False):  # noqa: N802, N803
        self._add(f"Error: {text}")


class Run:
    """One algorithm that runs in the background. Created, started and finished on the main thread."""

    _ids = count(1)

    def __init__(self, gateway, algorithm, given, client):
        self.id, self.gateway, self.client = f"run{next(self._ids)}", gateway, client
        self.algorithm = algorithm.create()
        self.parameters, self.given = policy.algorithm_parameters(self.algorithm, given), given
        self.status, self.percent, self.message, self.log, self.results = "running", 0.0, "", [], {}
        self.started, self.ended = time.time(), None
        self.method = methods.method(self.algorithm, given)
        if self.method:
            self.method["run"] = _identity(self.algorithm, self.parameters)
        self.feedback, self.context = _Log(self), QgsProcessingContext()
        project = QgsProject.instance()
        self.context.setProject(project)
        self.context.setFeedback(self.feedback)
        ok, reason = self.algorithm.checkParameterValues(self.parameters, self.context)
        if not ok:
            raise Refused(f"{algorithm.id()}: {reason}")
        run_with = dict(self.parameters)
        for p in self.algorithm.destinationParameterDefinitions():
            if p.type() != "fileDestination" and p.name() in run_with:
                run_with[p.name()] = QgsProcessingOutputLayerDefinition(run_with[p.name()], project)
        self.task = QgsProcessingAlgRunnerTask(self.algorithm, run_with, self.context, self.feedback)
        self.task.executed.connect(self._finished)
        QgsApplication.taskManager().addTask(self.task)

    def _finished(self, ok, results):
        try:
            if ok and not self.feedback.isCanceled():
                self._load(results)
                self.status = "finished"
            else:
                self.status = "cancelled" if self.feedback.isCanceled() else "failed"
        except Exception as e:  # noqa: BLE001 - a slot must not raise; the client gets the text
            self.log.append(f"Error: the result could not be loaded: {e}")
            self.status = "failed"
        self.ended, self.task = time.time(), None
        self._record()
        self.gateway.changed.emit()

    def _record(self):
        """Add the run to the Processing history of QGIS, as the Toolbox does, so reports can trace it."""
        try:
            from qgis.gui import QgsGui
            entry = {"algorithm_id": self.algorithm.id(), "client": self.client, "results": self.results,
                     "parameters": self.algorithm.asMap(self.parameters, self.context),
                     "python_command": self.algorithm.asPythonCommand(self.parameters, self.context),
                     "log": "\n".join(self.log[-30:])}
            command, ok = self.algorithm.asQgisProcessCommand(self.parameters, self.context)
            if ok:
                entry["process_command"] = command
            QgsGui.historyProviderRegistry().addEntry("processing", entry)
        except Exception as e:  # noqa: BLE001 - a slot must not raise; a missing history entry is not a failed run
            self.log.append(f"Warning: the run could not be added to the history: {type(e).__name__}")

    def _load(self, results):
        """Add the output layers to the project, as the Processing Toolbox does."""
        loaded = {}
        for source, details in self.context.layersToLoadOnCompletion().items():
            layer = QgsProcessingUtils.mapLayerFromString(source, self.context, True, details.layerTypeHint)
            if layer is None:
                self.log.append(f"Warning: the layer {details.name} could not be loaded.")
                continue
            details.setOutputLayerName(layer)
            QgsProject.instance().addMapLayer(self.context.takeResultLayer(layer.id()) or layer)
            if details.postProcessor():
                details.postProcessor().postProcessLayer(layer, self.context, self.feedback)
            loaded[details.outputName or details.name] = {"layer": layer.id(), "name": layer.name()}
        self.results = {k: plain(v) for k, v in results.items() if isinstance(v, (int, float, str))}
        self.results.update(loaded)

    def cancel(self):
        if self.status == "running":
            self.feedback.cancel()

    def summary(self):
        end = self.ended or time.time()
        out = {"run": self.id, "algorithm": self.algorithm.id(), "status": self.status,
               "percent": round(self.percent), "seconds": round(end - self.started, 1), "results": self.results,
               "log": self.log[-30:]}
        return {**out, "method": methods.brief(self.method)} if self.method else out


def describe(arguments):
    """The approval text of a run: the readable name of the tool and of every given parameter."""
    algorithm = find(arguments["algorithm"])
    given = arguments.get("parameters", {})
    checked = policy.algorithm_parameters(algorithm, given, preview=True)  # refuse before the user is asked
    lines = [algorithm.displayName()]
    service = getattr(algorithm, "NETWORK", "")
    if service:
        lines.append(tr("Sends the search area and dates to: {service}").format(service=service))
    for p in algorithm.parameterDefinitions():
        if p.name() in given:
            value = checked.get(p.name(), given[p.name()])
            names = [v.name() if isinstance(v, QgsMapLayer) else str(v) for v in
                     (value if isinstance(value, list) else [value])]
            if p.type() == "enum" and str(value).isdigit() and int(value) < len(p.options()):
                names = [p.options()[int(value)]]
            lines.append(f"{p.description()}: {', '.join(names)}")
    lines.append(tr("Review the results separately before sharing them with the client."))
    return "\n".join(lines)


def _tier(arguments):
    return policy.algorithm_tier(find(arguments["algorithm"]))


def _notes(call):
    """Reasons to ask before this run, also in a mode that would not: see methods.notes."""
    algorithm = find(call.arguments["algorithm"])
    given = call.arguments.get("parameters", {})
    found = methods.method(algorithm, given)
    before = found and call.gateway.methods.get((call.who, found["quantity"]))
    notes = methods.notes(found, before)
    if notes and before and before["run"] == _identity(algorithm, policy.algorithm_parameters(algorithm, given,
                                                                                              preview=True)):
        return []  # exactly the run that was confirmed: method, values and input layers
    return notes


def _identity(algorithm, checked):
    """What makes two runs the same to a person: the algorithm and everything it reads; output names do not matter."""
    outputs = {p.name() for p in algorithm.destinationParameterDefinitions()}
    return algorithm.id(), {name: [v.id() if isinstance(v, QgsMapLayer) else str(v)
                                   for v in (value if isinstance(value, list) else [value])]
                            for name, value in checked.items() if name not in outputs}


@tool("processing_run", "write", "run an analysis tool",
      "Run an algorithm in the background. Inputs are layer ids or names, or files in the readable folders. Outputs "
      "are temporary layers unless you give new file names; result layers are added to the project. Waits up to "
      "wait_seconds; when the run takes longer, follow it with processing_status.",
      {"algorithm": ALGORITHM, "parameters": {"type": "object", "description": "{parameter name: value}, see "
                                                                               "processing_algorithm_info."},
       "wait_seconds": {"type": "integer", "minimum": 0, "maximum": 600}}, ["algorithm", "parameters"],
      background=True, tier_of=_tier, preview=describe, warn=_notes)
def processing_run(call, algorithm, parameters, wait_seconds=45):
    def start():
        runs = call.gateway.runs
        if sum(r.status == "running" for r in runs.values()) >= 3:
            raise Refused("Three algorithms are already running. Wait until one has finished.")
        run = Run(call.gateway, find(algorithm), parameters, call.client)
        if run.method:
            call.gateway.methods[call.who, run.method["quantity"]] = run.method
        runs[run.id] = run
        for old in [k for k, r in runs.items() if r.status != "running"][:-50]:
            del runs[old]
        return run
    run = call.main(start)
    until = time.time() + wait_seconds
    while run.status == "running" and time.time() < until:
        if call.cancelled():
            run.cancel()
        call.report(run.percent)  # provider messages may include layer names, paths or coordinates
        time.sleep(0.2)
    return run.summary()


def _run(call, run):
    found = call.gateway.runs.get(run)
    if found is None or found.client != call.client:
        raise Refused(f"There is no run '{run}'. See processing_history.")
    return found


@tool("processing_status", "info", "check a running analysis", "Status, progress, results and messages of a run.",
      {"run": RUN}, ["run"])
def processing_status(call, run):
    return _run(call, run).summary()


@tool("processing_cancel", "view", "stop a running analysis", "Cancel a run that is still in progress.",
      {"run": RUN}, ["run"])
def processing_cancel(call, run):
    _run(call, run).cancel()
    return {"cancelling": run}


@tool("processing_history", "info", "list earlier runs",
      "Algorithms that you ran since QGIS was started, newest first.")
def processing_history(call):
    return {"runs": [{"run": r.id, "algorithm": r.algorithm.id(), "status": r.status, "parameters": r.given}
                     for r in reversed(call.gateway.runs.values()) if r.client == call.client]}
