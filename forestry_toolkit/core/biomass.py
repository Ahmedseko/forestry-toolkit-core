"""
Biomass and carbon of trees from published equations. No QGIS import.

Every equation gives oven-dry above-ground biomass in kg per tree from the diameter at breast height d (cm), the height
h (m), the wood density rho (oven-dry mass per green volume, g/cm³) and the environmental stress e of Chave et al. 2014.
"""
from collections import namedtuple
from math import exp, log

CO2 = 44 / 12  # mass of CO2 per mass of carbon

# needs: which of h, r (rho) and e it uses; dbh and height: range of the trees it was made from, None = not given
Equation = namedtuple("Equation", "title needs dbh height agb")


def _chave2005(a, b):
    return lambda d, h, rho, e: rho * exp(a + b * log(d) + 0.207 * log(d) ** 2 - 0.0281 * log(d) ** 3)


EQUATIONS = [
    # Chave et al. 2014, Global Change Biology 20:3177-3190, doi:10.1111/gcb.12629, equations 4 and 7; 4004 trees.
    Equation("Chave et al. 2014 with height (tropics)", "hr", (5, 212), None,
             lambda d, h, rho, e: 0.0673 * (rho * d ** 2 * h) ** 0.976),
    Equation("Chave et al. 2014 without height (tropics, needs E)", "re", (5, 212), None,
             lambda d, h, rho, e: exp(-1.803 - 0.976 * e + 0.976 * log(rho) + 2.673 * log(d) - 0.0299 * log(d) ** 2)),
    # Chave et al. 2005, Oecologia 145:87-99, doi:10.1007/s00442-005-0100-x; 2410 trees. Equations without height, the
    # correction for the logarithm is included. Upper diameters per forest type from its table 1.
    Equation("Chave et al. 2005, dry forest", "r", (5, 63.4), None, _chave2005(-0.667, 1.784)),
    Equation("Chave et al. 2005, moist forest", "r", (5, 156), None, _chave2005(-1.499, 2.148)),
    Equation("Chave et al. 2005, wet forest", "r", (5, 133.2), None, _chave2005(-1.239, 1.980)),
    Equation("Chave et al. 2005, mangrove", "r", (5, 42), None, _chave2005(-1.349, 1.980)),
    # Brown 1997, Estimating biomass and biomass change of tropical forests, FAO Forestry Paper 134, equation 3.2.4;
    # 170 trees.
    Equation("Brown 1997, moist forest (DBH only)", "", (5, 148), None,
             lambda d, h, rho, e: exp(-2.134 + 2.530 * log(d))),
    # Manuri et al. 2016, Forest Ecosystems 3:28, doi:10.1186/s40663-016-0087-2, model DG8; 108 trees.
    Equation("Manuri et al. 2016, dipterocarp forest in Kalimantan", "r", (13, 172), None,
             lambda d, h, rho, e: 0.277 * (d ** 2 * rho) ** 1.238),
    # Basuki et al. 2009, Forest Ecology and Management 257:1684-1694, doi:10.1016/j.foreco.2009.01.027; 122 trees.
    # ln(AGB) = -1.201 + 2.196 ln(d) with its correction factor, as printed in table 1 of Manuri et al. 2016.
    Equation("Basuki et al. 2009, dipterocarp forest in East Kalimantan (DBH only)", "", (6, 200), None,
             lambda d, h, rho, e: 0.318 * d ** 2.196),
    # Migolet et al. 2020, Forests 11:544, doi:10.3390/f11050544; 18 palms of 35 years in Gabon, h is the stem height.
    Equation("Migolet et al. 2020, old oil palm (stem height)", "h", (48.8, 57.9), (6.65, 10.0),
             lambda d, h, rho, e: 1.0007 * exp(-2.335 + 0.832 * log(d ** 2 * h))),
]


def own_equation(a, b, c, k):
    """a x d^b x h^c x rho^k with coefficients of the user."""
    return Equation(f"{a:g} x D^{b:g} x H^{c:g} x r^{k:g}", ("h" if c else "") + ("r" if k else ""), None, None,
                    lambda d, h, rho, e: a * d ** b * (h ** c if c else 1) * (rho ** k if k else 1))


def in_range(equation, d, h):
    """False for a tree outside the sizes the equation was made from."""
    return all(limits is None or limits[0] <= value <= limits[1]
               for value, limits in ((d, equation.dbh), (h, equation.height)))


def from_volume(volume, density, expansion):
    """Above-ground biomass (kg) of a stem volume (m³): density in g/cm³, expansion factor from stem to whole tree."""
    return volume * density * 1000 * expansion


def pools(agb, root_shoot, fraction):
    """(below-ground biomass, carbon of both pools, CO2 equivalent), in the unit of agb."""
    below = agb * root_shoot
    carbon = (agb + below) * fraction
    return below, carbon, carbon * CO2
