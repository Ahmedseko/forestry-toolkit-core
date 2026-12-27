"""Fire monitoring tools, and the shared helpers for web requests and API keys. Nothing here uses the internet."""
import json
import threading
import time
import unittest
from datetime import date, datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from tests import env
from qgis.core import QgsApplication, QgsFeedback, QgsNetworkAccessManager, QgsProcessingContext, QgsProcessingException
from qgis.PyQt.QtCore import QThread, QTimer, QUrl
from forestry_toolkit import net, secrets_store
from forestry_toolkit.algorithms import fire
from forestry_toolkit.core import firms
from forestry_toolkit.core.common import Cancelled

KEY = "0123456789abcdef0123456789abcdef"  # the form of a MAP_KEY, not a real one  # pragma: allowlist secret


class _Handler(BaseHTTPRequestHandler):
    """/<status>/... answers with that status, /slow/... after a second. A posted {...} comes back, else a page."""

    def do_GET(self):  # noqa: N802
        kind = self.path.split("/")[1]
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if kind == "slow":
            time.sleep(1.5)
        self.send_response(200 if kind == "slow" else int(kind))
        if kind == "302":
            self.send_header("Location", f"http://localhost:{self.server.server_port}/200/other-server")
        self.end_headers()
        said = f"<html><head><title>x</title></head><body>Sorry, {self.path} {self.headers.get('X-Key')}</body></html>"
        try:
            self.wfile.write(body if body.startswith(b"{") else said.encode())
        except OSError:
            pass  # the client gave up, as the test wants

    do_POST = do_GET

    def log_message(self, *args):
        pass


class Net(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"
        cls.log = []
        QgsApplication.messageLog().messageReceived.connect(cls._keep)

    @classmethod
    def _keep(cls, *args):
        cls.log.append(str(args[0]))

    @classmethod
    def tearDownClass(cls):
        QgsApplication.messageLog().messageReceived.disconnect(cls._keep)
        cls.server.shutdown()
        cls.server.server_close()

    def error(self, path, function=net.get, *args, **kwargs):
        with self.assertRaises(ValueError) as caught:
            function(self.url + path, *args, **kwargs)
        QgsApplication.processEvents()
        self.assertNotIn(KEY, str(caught.exception) + "".join(self.log))
        return str(caught.exception)

    def test_get_and_post(self):
        self.assertIn(b"/200/a", net.get(self.url + "200/a"))
        cache = QgsNetworkAccessManager.instance().cache()
        self.assertFalse(cache.metaData(QUrl(self.url + "200/a")).isValid(), "the address must not be kept on disk")
        self.assertEqual(net.post_json(self.url + "200/a", {"limit": 5}), {"limit": 5})
        with mock.patch.object(net, "get", lambda *args: b'{"a": 1}'):
            self.assertEqual(net.get_json(self.url), {"a": 1})
        for address in (Path(__file__).as_uri(), "example.org/x", ""):
            with self.assertRaisesRegex(ValueError, "must start with https"):
                net.get(address)

    def test_every_failure_is_readable_and_hides_the_key(self):
        for status, words in ((401, "API key"), (403, "API key"), (404, "nothing at this address"),
                              (429, "too many requests"), (400, "did not accept"), (503, "Try again later")):
            with self.subTest(status):
                text = self.error(f"{status}/csv/{KEY}/x?MAP_KEY={KEY}", headers={"X-Key": "Bearer " + KEY})
                self.assertIn(words, text)
                self.assertIn(f"HTTP {status}", text)
                self.assertIn('The server says: "Sorry, /', text)
        self.assertIn("not valid JSON", self.error("200/" + KEY, net.post_json, None, {"X-Key": KEY}))
        self.assertIn("not valid JSON", self.error("200/" + KEY, net.get_json))

    def test_no_connection_timeout_and_redirect(self):
        self.assertIn("within 0.3 seconds", self.error("slow/" + KEY, timeout_s=0.3))
        self.assertIn("No connection", self.error("302/" + KEY, headers={"X-Key": KEY}))  # to another server
        with self.assertRaisesRegex(ValueError, "No connection to nowhere.invalid"):
            net.get("https://nowhere.invalid/" + KEY)

    def test_cancel(self):
        feedback = QgsFeedback()
        QTimer.singleShot(200, feedback.cancel)
        start = time.time()
        with self.assertRaises(Cancelled):
            net.get(self.url + "slow/x", feedback=feedback)
        self.assertLess(time.time() - start, 1.0)
        with self.assertRaises(Cancelled):
            net.get(self.url + "200/x", feedback=feedback)
        # The usual case: the tool waits in its own thread, the user presses Cancel in the main thread.
        feedback, start = QgsFeedback(), time.time()
        QTimer.singleShot(200, feedback.cancel)
        self.assertIsInstance(in_thread(lambda: net.get(self.url + "slow/x", feedback=feedback)), Cancelled)
        self.assertLess(time.time() - start, 1.0)

    def test_works_in_a_background_thread(self):
        self.assertIn(b"/200/thread", in_thread(lambda: net.get(self.url + "200/thread")))


def in_thread(work):
    """Result of work() run in a QThread while the main thread keeps handling events."""
    class Worker(QThread):
        def run(self):
            try:
                self.result = work()
            except Exception as e:  # noqa: BLE001 - handed to the test
                self.result = e
    worker = Worker()
    worker.start()
    while not worker.isFinished():
        QgsApplication.processEvents()
        time.sleep(0.01)
    return worker.result


class Secrets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        manager = QgsApplication.authManager()
        manager.setPasswordHelperEnabled(False)  # never look into the password store of the computer
        manager.setMasterPassword("only for this test", True)

    def test_store_read_and_delete(self):
        self.assertEqual(secrets_store.get_secret("test"), "")
        secrets_store.set_secret("test", KEY)
        self.assertTrue(secrets_store.has_secret("test"))
        self.assertEqual(secrets_store.get_secret("test"), KEY)
        self.assertEqual(in_thread(lambda: secrets_store.get_secret("test")), KEY)
        for path in (env.TMP / "profile").rglob("*"):
            if path.is_file():
                self.assertNotIn(KEY.encode(), path.read_bytes(), path)
        secrets_store.delete_secret("test")
        secrets_store.delete_secret("test")
        self.assertFalse(secrets_store.has_secret("test"))

    def test_a_locked_database_is_an_error_not_an_empty_key(self):
        secrets_store.set_secret("test", KEY)
        manager = QgsApplication.authManager()
        manager.clearMasterPassword()
        try:
            self.assertTrue(secrets_store.has_secret("test"))
            with self.assertRaisesRegex(ValueError, "locked"):
                secrets_store.get_secret("test")
            with self.assertRaisesRegex(ValueError, "locked"):
                secrets_store.set_secret("test", KEY)
        finally:
            manager.setMasterPassword("only for this test", True)
            secrets_store.delete_secret("test")


# ---- FIRMS. The columns are those of the API documentation, the places and values are invented.
VIIRS = ("latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,instrument,confidence,version,"
         "bright_ti5,frp,daynight\n")
MODIS = VIIRS.replace("bright_ti4", "brightness").replace("bright_ti5", "bright_t31")
AVAILABLE = (b"data_id,min_date,max_date\nMODIS_NRT,2026-08-01,2026-12-20\nMODIS_SP,2000-11-01,2026-07-31\n"
             b"VIIRS_NOAA20_NRT,2026-09-01,2026-12-20\nVIIRS_NOAA20_SP,2018-04-01,2026-08-31\n"
             b"VIIRS_SNPP_NRT,2026-08-01,2026-11-02\nVIIRS_SNPP_SP,2012-01-20,2026-07-31\n")


def viirs(lat, lon, day="2026-12-01", clock="634", level="n", satellite="N20", frp="4.5"):
    return f"{lat},{lon},331.2,0.39,0.36,{day},{clock},{satellite},VIIRS,{level},2.0NRT,295.1,{frp},D\n"


def modis(lat, lon, percent, day="2026-12-01", clock="1712"):
    return f"{lat},{lon},331.2,1.1,1.0,{day},{clock},Terra,MODIS,{percent},6.1NRT,295.1,20.1,N\n"


class FakeFirms:
    """Stands in for net.get(). answers maps a source to its CSV lines; every address asked for is kept in urls."""

    def __init__(self, answers=None, used=0, area=None):
        self.answers, self.used, self.area, self.urls = answers or {}, used, area, []

    def __call__(self, url, headers=None, feedback=None, timeout_s=60):
        self.urls.append(url)
        if "mapkey_status" in url:
            return json.dumps({"transaction_limit": 5000, "current_transactions": self.used,
                               "transaction_interval": "10 minutes"}).encode()
        if "data_availability" in url:
            return AVAILABLE
        if self.area is not None:
            return self.area
        source = url.split("/")[-4]
        return ((MODIS if source.startswith("MODIS") else VIIRS) + "".join(self.answers.get(source, ()))).encode()

    @property
    def searches(self):
        return [url.split("/")[-4:] for url in self.urls if "/api/area/" in url]


def hotspots(server, **parameters):
    parameters = {"EXTENT": "116,117,-3,-2 [EPSG:4326]", "START": "2026-12-01", "END": "2026-12-01", "MAP_KEY": KEY,
                  "BUFFER": 0, **parameters}
    with mock.patch.object(net, "get", server):
        return env.run("firmshotspots", **parameters)


class FirmsAnswers(unittest.TestCase):
    def test_requests_use_standard_data_first_and_at_most_five_days(self):
        available = firms.parse_availability(AVAILABLE)
        requests, gaps = firms.plan(["VIIRS_SNPP"], date(2026, 7, 25), date(2026, 8, 8), available)
        self.assertEqual(requests, [("VIIRS_SNPP_SP", date(2026, 7, 25), 5), ("VIIRS_SNPP_SP", date(2026, 7, 30), 2),
                                    ("VIIRS_SNPP_NRT", date(2026, 8, 1), 5), ("VIIRS_SNPP_NRT", date(2026, 8, 6), 3)])
        self.assertEqual(gaps, [])
        # The list ends on 2 November; the next day is still asked for, the days after it are reported.
        requests, gaps = firms.plan(["VIIRS_SNPP", "VIIRS_NOAA21"], date(2026, 11, 1), date(2026, 11, 6), available)
        self.assertEqual(requests, [("VIIRS_SNPP_NRT", date(2026, 11, 1), 3)])
        self.assertEqual(gaps, [("VIIRS_SNPP", date(2026, 11, 4), date(2026, 11, 6)),
                                ("VIIRS_NOAA21", date(2026, 11, 1), date(2026, 11, 6))])

    def test_confidence_classes(self):
        for text, expected in (("l", "low"), ("n", "nominal"), ("h", "high"), ("nominal", "nominal"), ("0", "low"),
                               ("29", "low"), ("30", "nominal"), ("79", "nominal"), ("80", "high"), ("100", "high")):
            self.assertEqual(firms.confidence(text), (expected, int(text) if text.isdigit() else None))
        for text in ("", "x", "101", "-5"):
            with self.assertRaises(ValueError):
                firms.confidence(text)

    def test_dates_and_times(self):
        half_past = datetime(2026, 12, 1, 5, 30)
        for day, clock in (("2026-12-01", "530"), ("2026-12-01", "05:30"), ("2026/12/01", "0530"),
                           ("2026-12-01T00:00:00Z", "5:30:00"), ("2026-12-01T05:30:00Z", ""), ("2026-12-01 05:30", ""),
                           ("2026/12/01 05:30:00.000", ""), ("2026/12/01 05:30:00+00", ""),
                           ("2026-12-01T12:30:00+07:00", ""), ("2026-12-01 01:00:00-0430", "")):
            self.assertEqual(firms.moment(day, clock), half_past, (day, clock))
        self.assertEqual(firms.moment("2026-12-01"), datetime(2026, 12, 1))
        self.assertEqual(firms.moment("2026-12-01", "5"), datetime(2026, 12, 1, 0, 5))
        for day, clock in (("", ""), ("1 December", ""), ("2026-13-01", ""), ("2026-12-01", "2460"), ("", "0530")):
            self.assertIsNone(firms.moment(day, clock), (day, clock))

    def test_fires(self):
        fires = firms.parse_fires((VIIRS + viirs(-2.5, 116.5, clock="5") + viirs(-2.6, 116.6, frp="")).encode())
        self.assertEqual(fires[0], (-2.5, 116.5, datetime(2026, 12, 1, 0, 5), "NOAA-20", "VIIRS", "nominal", None, 4.5,
                                    "day", None))
        self.assertIsNone(fires[1].frp)
        standard = VIIRS.strip() + ",type\n" + viirs(-2.5, 116.5, satellite="N").strip() + ",1\n"
        self.assertEqual(firms.parse_fires(standard.encode())[0][3::6], ("S-NPP", "volcano"))
        self.assertEqual(firms.parse_fires((MODIS + modis(-2.5, 116.5, 80)).encode())[0][5:7], ("high", 80))
        self.assertEqual(firms.parse_fires(VIIRS.encode()), [])

    def test_a_message_or_a_broken_file_is_never_an_empty_answer(self):
        for answer, words in ((b"Invalid MAP_KEY.", "Invalid MAP_KEY"), (b"", "empty"),
                              (b"Invalid area. Expects [west,south,east,north]", "Expects"),
                              (b"<html><body>Error, try later</body></html>", '"Error, try later"'),
                              ((VIIRS + viirs(-2.5, 116.5))[:-20].encode(), "cut off"),
                              ((VIIRS + viirs(-2.5, "x")).encode(), "Line 2"),
                              ((VIIRS + viirs(-2.5, 216.5)).encode(), "position"),
                              ((VIIRS + viirs(-2.5, 116.5, level="?")).encode(), "unknown confidence")):
            with self.subTest(answer[-60:]), self.assertRaisesRegex(ValueError, words):
                firms.parse_fires(answer)
        with self.assertRaisesRegex(ValueError, "does not accept this MAP_KEY.*Invalid MAP_KEY"):
            firms.parse_status(b"Invalid MAP_KEY.")

    def test_search_box(self):
        west, south, east, north = firms.search_box(116, -61, 117, -60, 25)
        self.assertAlmostEqual((north + 60) * 111.4, 25, delta=0.2)  # 111.4 km per degree of latitude at 60 degrees
        self.assertAlmostEqual((116 - west) * 54.1, 25, delta=0.2)  # and 54.1 km per degree of longitude at 61
        self.assertEqual(firms.search_box(-180, -90, 180, 90, 100), (-180, -90, 180, 90))
        for bad in ((float("nan"), 0, 1, 1), (116, -3, 117, 95), (500000, 0, 500001, 1)):
            with self.assertRaisesRegex(ValueError, "no valid position"):
                firms.search_box(*bad)


class Firms(unittest.TestCase):
    def test_points_of_all_satellites_without_duplicates(self):
        server = FakeFirms({"VIIRS_NOAA20_NRT": [viirs(-2.5, 116.5), viirs(-2.5, 116.5), viirs(-2.6, 116.5, level="l")],
                            "MODIS_NRT": [modis(-2.51, 116.51, 25), modis(-2.52, 116.52, 95)]})
        out, log = hotspots(server)
        rows = env.rows(out["OUTPUT"])
        self.assertEqual(out["COUNT"], 4, log.text)
        self.assertEqual([rows[0][k] for k in ("acq_date", "acq_time", "satellite", "confidence", "frp_mw", "source")],
                         ["2026-12-01", "06:34", "NOAA-20", "nominal", 4.5, "VIIRS_NOAA20_NRT"])
        self.assertEqual(rows[0]["utc"].toUTC().toString("yyyy-MM-dd hh:mm"), "2026-12-01 06:34")
        self.assertEqual([r["conf_pct"] for r in rows[2:]], [25, 95])
        self.assertEqual(server.searches[0], ["VIIRS_NOAA20_NRT", "116.00000,-3.00000,117.00000,-2.00000", "1",
                                              "2026-12-01"])
        for words in ("VIIRS_NOAA20_NRT: 2", "MODIS_NRT: 2", "no data of VIIRS_SNPP from 2026-12-01", "NASA's Fire"):
            self.assertIn(words, log.text)
        self.assertNotIn(KEY, log.text)
        self.assertEqual(hotspots(server, CONFIDENCE=1)[0]["COUNT"], 2)
        self.assertEqual(hotspots(server, CONFIDENCE=2)[0]["COUNT"], 1)
        fire._heat_map(out["OUTPUT"])
        self.assertEqual(out["OUTPUT"].renderer().type(), "heatmapRenderer")

    def test_area_in_another_crs_with_buffer(self):
        # An L-shaped area in UTM zone 50 S. The last point is in its bounding box, but 5 km from the L itself.
        layer = env.vector("Polygon", ["POLYGON((500000 9700000,520000 9700000,520000 9702000,502000 9702000,"
                                       "502000 9720000,500000 9720000,500000 9700000))"])
        to_degrees = {"inside": (-2.7043, 117.0090), "800 m north": (-2.6885, 117.09), "corner": (-2.6, 117.1)}
        server = FakeFirms({"VIIRS_NOAA20_NRT": [viirs(*p) for p in to_degrees.values()]})
        out, log = hotspots(server, EXTENT=None, AREA=layer, BUFFER=1, SATELLITES=[0])
        self.assertEqual([round(f.geometry().asPoint().y(), 4) for f in out["OUTPUT"].getFeatures()],
                         [-2.7043, -2.6885])
        box = [float(v) for v in server.searches[0][1].split(",")]
        for found, expected in zip(box, (116.991, -2.723, 117.189, -2.524)):
            self.assertAlmostEqual(found, expected, delta=0.002)

    def test_long_period_and_default_period(self):
        server = FakeFirms()
        out, log = hotspots(server, START="2026-08-25", END="2026-09-07", SATELLITES=[0])
        self.assertEqual([s[0] + s[2] + s[3] for s in server.searches], [
            "VIIRS_NOAA20_SP5" + "2026-08-25", "VIIRS_NOAA20_SP2" + "2026-08-30", "VIIRS_NOAA20_NRT5" + "2026-09-01",
            "VIIRS_NOAA20_NRT2" + "2026-09-06"])
        self.assertIn("No hotspots found. Searched from longitude 116.000 to 117.000", log.text)
        with mock.patch(f"{__name__}.AVAILABLE", AVAILABLE.replace(b"2026-12-20", b"2099-12-31")):
            server = FakeFirms()
            hotspots(server, START=None, END="2099-01-01", SATELLITES=[0])
        yesterday = datetime.now(timezone.utc).date() - timedelta(1)
        self.assertEqual([s[2:] for s in server.searches], [["2", yesterday.isoformat()]])

    def test_problems_are_explained_and_the_key_stays_hidden(self):
        said = f"Exceeding allowed transaction limit, key {KEY}".encode()
        for server, parameters, words in (
                (FakeFirms(area=said), {}, r"message instead of data.*transaction limit, key \*\*\*"),
                (FakeFirms(used=4998), {"SATELLITES": [0, 3], "START": "2026-11-29"}, "take 6 trans.* 2 of 5000"),
                (FakeFirms(), {"SATELLITES": [1]}, "no data of these satellites"),
                (FakeFirms(), {"EXTENT": None}, "Choose where to search"),
                (FakeFirms(), {"START": "2026-12-05"}, "no days to search"),
                (FakeFirms(), {"MAP_KEY": "../" + KEY}, "only letters and digits")):
            with self.subTest(words), self.assertRaisesRegex(QgsProcessingException, words) as caught:
                hotspots(server, **parameters)
            self.assertNotIn(KEY, str(caught.exception))

    def test_stored_key(self):
        Secrets.setUpClass()
        with self.assertRaisesRegex(QgsProcessingException, "needs a free MAP_KEY"):
            hotspots(FakeFirms(), MAP_KEY="")
        secrets_store.set_secret("firms", KEY)
        try:
            server = FakeFirms()
            hotspots(server, MAP_KEY=None)
            self.assertIn(KEY, server.urls[0])
        finally:
            secrets_store.delete_secret("firms")

    def test_key_is_not_in_the_history(self):
        tool = QgsApplication.processingRegistry().algorithmById("forestry:firmshotspots")
        context = QgsProcessingContext()
        given = {"MAP_KEY": KEY, "DAYS": 3}
        text = (tool.asPythonCommand(given, context) + str(tool.asMap(given, context))
                + str(tool.asQgisProcessCommand(given, context)))
        self.assertIn("DAYS", text)
        self.assertNotIn(KEY, text)


class Analysis(unittest.TestCase):
    AREAS = ["POLYGON((500000 9700000,505000 9700000,505000 9705000,500000 9705000,500000 9700000))",
             "POLYGON((520000 9700000,525000 9700000,525000 9705000,520000 9705000,520000 9700000))",
             "POLYGON((504000 9700000,506000 9700000,506000 9705000,504000 9705000,504000 9700000))",
             "POLYGON((580000 9700000,585000 9700000,585000 9705000,580000 9705000,580000 9700000))"]
    # x, y, date, time: a line of four in the first area, the last two also in the third area; the same place ten days
    # later; two hotspots 700 m west of the second area; one far away.
    POINTS = [(503000, 9701000, "2026-12-01", "634"), (503800, 9701000, "2026-12-01", "1812"),
              (504600, 9701000, "2026-12-02", "0612"), (504600, 9701700, "2026-12-03", "18:05"),
              (503000, 9701000, "2026-12-13", "0634"), (519300, 9702000, "2026-12-02", "0634"),
              (518700, 9702000, "2026-12-02", "0634"), (550000, 9702000, "2026-12-02", "0634")]

    @classmethod
    def setUpClass(cls):
        cls.hotspots = env.vector("Point", [f"POINT({p[0]} {p[1]})" for p in cls.POINTS],
                                  "ACQ_DATE:string,ACQ_TIME:string", [p[2:] for p in cls.POINTS])
        cls.areas = env.vector("Polygon", cls.AREAS, "name:string", [["North; east"], ["River"], ["Hill"], ["Lake"]])

    def test_events_areas_and_report(self):
        report = str(env.TMP / "hotspots.html")
        out, log = env.run("hotspotanalysis", INPUT=self.hotspots, DATE="ACQ_DATE", TIME="ACQ_TIME", AREAS=self.areas,
                           AREA_NAME="name", REPORT=report)
        points = env.rows(out["OUTPUT"])
        self.assertEqual([p["event"] or None for p in points], [1, 1, 1, 1, None, 2, 2, None], log.text)
        self.assertNotIn("time of day", log.text)
        self.assertEqual([p["status"] for p in points], ["inside"] * 5 + ["near", "outside", "outside"])
        self.assertEqual([p["area"] for p in points[:4]], ["North; east", "North; east"] + ["Hill; North; east"] * 2)
        self.assertAlmostEqual(points[5]["dist_m"], 700 / 0.9996, delta=0.5)  # scale factor of UTM at this place
        self.assertEqual(points[0]["ACQ_TIME"], "634")
        self.assertEqual((out["EVENT_COUNT"], out["INSIDE_COUNT"], out["NEAR_COUNT"]), (2, 5, 1))

        events = env.rows(out["EVENTS"])
        self.assertEqual([(e["event"], e["hotspots"], e["hours"], e["status"]) for e in events],
                         [(1, 4, 59.5, "inside"), (2, 2, 0, "near")])
        self.assertEqual(events[0]["first_utc"].toUTC().toString("yyyy-MM-dd hh:mm"), "2026-12-01 06:34")
        # A triangle of 1600 x 700 m, enlarged by r = 187.5 m: area + perimeter * r + a circle of 32 corners.
        shape = next(out["EVENTS"].getFeatures()).geometry()
        self.assertAlmostEqual(shape.area(), 560000 + 4046.4 * 187.5 + 109738, delta=1000)

        summary = [(r["area"], r["hotspots"], r["near"], r["events"]) for r in env.rows(out["SUMMARY"])]
        self.assertEqual(summary, [("North; east", 5, 0, 1), ("Hill", 2, 0, 1), ("River", 0, 1, 1), ("Lake", 0, 0, 0)])
        html = Path(report).read_text(encoding="utf-8")
        for words in ("not proof of a fire and not a burned area", "3 of 4 areas", "River", "2026-12-04: 0",
                      "NASA&#x27;s Fire", "Fire events"):
            self.assertIn(words, html)
        self.assertNotIn("Lake", html)

    def test_result_of_the_download_without_areas(self):
        server = FakeFirms({"VIIRS_NOAA20_NRT": [viirs(-2.5, 116.5), viirs(-2.503, 116.5, clock="1811")]})
        out, log = env.run("hotspotanalysis", INPUT=hotspots(server)[0]["OUTPUT"], HOURS=12)
        self.assertEqual([p["event"] for p in env.rows(out["OUTPUT"])], [1, 1], log.text)
        self.assertEqual(out["OUTPUT"].crs().authid(), "EPSG:4326")
        self.assertNotIn("status", [f.name() for f in out["OUTPUT"].fields()])
        self.assertEqual([(r["area"], r["hotspots"], r["events"]) for r in env.rows(out["SUMMARY"])], [("all", 2, 1)])
        out, _ = env.run("hotspotanalysis", INPUT=hotspots(server)[0]["OUTPUT"], HOURS=11)
        self.assertEqual(out["EVENT_COUNT"], 0)

    def test_dates_that_cannot_be_read(self):
        with self.assertRaisesRegex(QgsProcessingException, "no field 'utc'"):
            env.run("hotspotanalysis", INPUT=self.hotspots)
        with self.assertRaisesRegex(QgsProcessingException, "no readable date"):
            env.run("hotspotanalysis", INPUT=self.hotspots, DATE="ACQ_TIME")
        some = env.vector("Point", ["POINT(500000 9700000)"] * 3, "d:string", [["2026-12-01"], [None], ["2026-12-02"]])
        report = env.TMP / "no_time.html"
        out, log = env.run("hotspotanalysis", INPUT=some, DATE="d", REPORT=str(report))
        self.assertIn("No hotspot has a time of day", log.text)
        self.assertIn("No hotspot has a time of day", report.read_text(encoding="utf-8"))
        self.assertEqual([p["event"] or None for p in env.rows(out["OUTPUT"])], [1, None, 1])
        self.assertIn("1 hotspots have no readable date", log.text)


if __name__ == "__main__":
    unittest.main()
