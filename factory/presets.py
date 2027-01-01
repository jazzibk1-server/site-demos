#!/usr/bin/env python3
"""Stage 3: one preset per (trade family, country), in the dict shape build.py uses.

    from presets import PRESETS, TAX_TO_FAMILY
    PRESETS[("lawn", "US")]          -> dict (currency, minimumCharge, costs, headline, lede, items, ...)
    TAX_TO_FAMILY["gardener"]        -> "lawn"

EVERY PRICE IN THIS FILE IS AN EXAMPLE. None is a business's own price and none is a market rate.
US numbers come from fairquote-kits/trades.py where that trade exists there (lawn, clean, windows, detail,
petwaste, lights); everything else, and every UK number, is a plain round figure chosen so the calculator has
something to add up. Each preset carries examplePrices=True and the page says so until an owner claims it.

Fields beyond build.py's:
  examplePrices  always True
  graphic        which drawing site.js shows: van, patio, lawn, home, vehicle, pets, pool, tree, snow
                 (anything else falls back to the job-ticket drawing)
  tally          [singular, plural] for the note under the drawing: "3 visits and jobs on your quote"
  lede           has two slots: {town} and {book} (see BOOK: it depends on what the phone can receive)
Item fields: label, hint, price, mins, material, load (share of the drawing one tap fills), per, max (tap limit).

Run `python3 factory/presets.py` for a table of every family.
"""
import ast
import copy
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load_build_py():
    """build.py builds the 20 demos when imported, so take only its definitions (costs, it, PRESET)."""
    src = open(os.path.join(ROOT, "build.py"), encoding="utf-8").read()
    keep = []
    for node in ast.parse(src).body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            keep.append(node)
        elif isinstance(node, ast.FunctionDef) and node.name == "it":
            keep.append(node)
        elif isinstance(node, ast.Assign) and any(
                isinstance(t, ast.Name) and t.id in ("UK_COSTS", "US_COSTS", "PRESET") for t in node.targets):
            keep.append(node)
    ns = {}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "build.py", "exec"), ns)
    return ns


_b = _load_build_py()
UK_COSTS, US_COSTS, BUILD_PRESET = _b["UK_COSTS"], _b["US_COSTS"], _b["PRESET"]


def it(label, hint, price, mins, material, load, per=None, max=None):
    d = _b["it"](label, hint, price, mins, material, load, per)
    if max:
        d["max"] = max
    return d


def costs(base, **kw):
    return dict(base, **kw)


# How the lede ends, by what the listed phone can receive. build_sites.py picks one per lead.
BOOK = {
    "wa": "book by WhatsApp or phone",     # UK mobile
    "sms": "book by text or phone",        # US number
    "call": "call to book",                # UK landline: no WhatsApp, no text
}

GRAPHICS = ("van", "patio", "lawn", "home", "vehicle", "pets", "pool", "tree", "snow", "ticket")

# Colour themes site.css knows ("" is the default blue). build_sites.py picks one per lead from this list.
THEMES = {
    "lawn": ["green", "teal", ""], "tree": ["green", "orange", "teal"],
    "clean": ["teal", "sky", "plum", ""], "carpet": ["plum", "teal", "sky"], "windows": ["sky", "", "teal"],
    "wash": ["teal", "sky", "plum", ""], "gutter": ["", "sky", "green"], "clear": ["", "green", "orange", "sky", "plum"],
    "detail": ["", "plum", "orange"], "handyman": ["orange", "", "green"], "move": ["plum", "green", "", "orange"],
    "dogwalk": ["orange", "green", "plum"], "pool": ["sky", "teal", ""], "chimney": ["orange", "", "plum"],
    "pest": ["green", "", "orange"], "snow": ["sky", "", "plum"], "petwaste": ["green", "teal", "orange"],
    "lights": ["plum", "green", ""], "paint": ["orange", "plum", "teal", ""],
}

TAX_TO_FAMILY = {
    "lawn_service": "lawn", "landscaping": "lawn", "gardener": "lawn",
    "tree_service": "tree",
    "home_cleaning": "clean", "cleaning_service": "clean",
    "carpet_cleaning": "carpet",
    "window_washing": "windows",
    "pressure_washing": "wash",
    "gutter_service": "gutter",
    "junk_removal_and_hauling": "clear",
    "auto_detailing": "detail",
    "handyman": "handyman",
    "mover": "move",
    "dog_walker": "dogwalk", "pet_sitting": "dogwalk",
    "pool_cleaning": "pool",
    "chimney_sweep": "chimney",
    "pest_control_service": "pest",
    "snow_removal_service": "snow",
    "pet_waste_removal": "petwaste",
    "holiday_decorating_service": "lights",
    "painting": "paint",
}

TAP = "Your price updates as you go."
LEDE = "{what} in {{town}}. Build your price below, then {{book}}."


def preset(currency, minimum, cost, headline, what, graphic, tally, empty, title, hint, services_title, services, items):
    return dict(
        currency=currency, minimumCharge=minimum, costs=cost, headline=headline, lede=LEDE.format(what=what),
        emptyNote=empty, calcTitle=title, calcHint=hint, servicesTitle=services_title, services=services,
        items=items, graphic=graphic, tally=tally, examplePrices=True)


PRESETS = {}

# ---- clear, wash, move (UK): build.py's own three families, reused as they are ----
for _key, _graphic, _tally in ((("clear", "UK"), "van", None), (("clear", "US"), "van", None),
                               (("wash", "UK"), "patio", None), (("wash", "US"), "patio", None),
                               (("move", "UK"), "van", None)):
    _p = copy.deepcopy(BUILD_PRESET[_key])
    _p["lede"] = (_p["lede"].replace("book by WhatsApp or phone", "{book}").replace("book by text or phone", "{book}"))
    _p.update(graphic=_graphic, examplePrices=True)
    PRESETS[_key] = _p

PRESETS[("move", "US")] = preset(
    "$", 80, costs(US_COSTS), ["One item or", "the whole house."], "Local moves and deliveries", "van", None,
    "Add items and watch the truck fill", "What are we moving?", "Tap plus for each thing. " + TAP,
    "Moves and deliveries",
    [["Home and apartment moves", "Local moves loaded, carried and placed where you want them."],
     ["Single items", "Couches, beds, appliances and marketplace pickups."],
     ["Haul-away", "Unwanted furniture and junk taken off your hands."]],
    [it("Single item", "Couch, bed, washer", 80, 30, 0, .1),
     it("A few items", "Up to a quarter of the truck", 150, 45, 0, .25),
     it("Half truck", "A room or a studio", 300, 90, 0, .5),
     it("Full truck", "A one or two bedroom home", 550, 180, 0, 1),
     it("Extra helper", "For heavy or awkward jobs", 60, 0, 0, 0, "per job")])

# ---- lawn (lawn_service, landscaping, gardener). US: fairquote-kits lawn-care ----
PRESETS[("lawn", "US")] = preset(
    "$", 40, costs(US_COSTS, crew=1, wage=20, miles=8), ["Lawn sorted.", "Price up front."],
    "Lawn mowing and yard care", "lawn", ["visit or job", "visits and jobs"],
    "Add a visit and watch the lawn get mown", "What does the yard need?",
    "Pick your lawn size, then add any extras. " + TAP, "Yard care, kept simple",
    [["Mowing", "Mowed, edges trimmed and clippings blown off the paths, every visit."],
     ["Hedges and beds", "Shrubs shaped and bed edges kept sharp."],
     ["Seasonal cleanups", "Leaves, overgrowth and the first cut of the year."]],
    [it("Small lawn", "Mow, trim and blow", 45, 30, 2, .34, "per visit"),
     it("Medium lawn", "Mow, trim and blow", 60, 45, 3, .5, "per visit"),
     it("Large lawn", "Mow, trim and blow", 85, 70, 5, 1, "per visit"),
     it("Edging", "Beds and walkways", 20, 15, .5, .1, "per visit"),
     it("Hedge or shrub trimming", "Shaped and cleared up", 60, 60, 2, .2, "per hour"),
     it("Leaf cleanup", "Raked, blown and bagged", 55, 60, 3, .2, "per hour")])
PRESETS[("lawn", "UK")] = preset(
    "£", 25, costs(UK_COSTS, crew=1, miles=6), ["Garden sorted.", "Price up front."],
    "Lawn mowing and garden maintenance", "lawn", ["visit or job", "visits and jobs"],
    "Add a visit and watch the lawn get mown", "What does the garden need?",
    "Pick your lawn size, then add any extras. " + TAP, "Garden care, kept simple",
    [["Lawn mowing", "Mown, edged and the clippings taken off the paths, every visit."],
     ["Hedges and borders", "Hedges cut and shaped, borders weeded and tidied."],
     ["Garden tidy-ups", "Overgrown gardens cut back and the green waste taken away."]],
    [it("Small lawn", "Mow and edge", 25, 30, 1, .34, "per visit"),
     it("Medium lawn", "Mow and edge", 35, 45, 2, .5, "per visit"),
     it("Large lawn", "Mow and edge", 50, 70, 3, 1, "per visit"),
     it("Hedge trimming", "Cut, shaped and cleared away", 35, 60, 1, .2, "per hour"),
     it("Garden tidy-up", "Weeding, pruning and leaf clearing", 30, 60, 1, .2, "per hour"),
     it("Green waste taken away", "One bulk bag", 15, 10, 6, .1, "per bag")])

# ---- tree ----
PRESETS[("tree", "US")] = preset(
    "$", 150, costs(US_COSTS, wage=24), ["Trees tamed.", "Price up front."],
    "Tree trimming, removal and stump grinding", "tree", ["tree job", "tree jobs"],
    "Add a job and watch the tree get tidy", "What needs cutting?",
    "Tap plus for each tree or stump. Big removals are priced after a look. " + TAP, "Tree work, done safely",
    [["Trimming and pruning", "Dead wood out, crowns thinned and branches lifted off roofs and wires."],
     ["Removals", "Trees taken down in sections and hauled away."],
     ["Stumps and brush", "Stumps ground below the surface and brush cleared."]],
    [it("Small tree trim", "Up to about 15 ft tall", 150, 60, 10, .17, "per tree"),
     it("Medium tree trim", "About 15 to 30 ft tall", 350, 120, 25, .34, "per tree"),
     it("Large tree trim", "Over 30 ft tall", 700, 240, 50, .5, "per tree"),
     it("Small tree removal", "Cut down and hauled off, up to about 15 ft", 300, 120, 40, .34, "per tree"),
     it("Stump grinding", "Ground below the surface", 150, 45, 15, .17, "per stump"),
     it("Brush haul-away", "Branches and cuttings", 120, 30, 40, .17, "per load")])
PRESETS[("tree", "UK")] = preset(
    "£", 100, costs(UK_COSTS), ["Trees tamed.", "Price up front."],
    "Tree surgery, pruning and hedge work", "tree", ["tree job", "tree jobs"],
    "Add a job and watch the tree get tidy", "What needs cutting?",
    "Tap plus for each tree or stump. Big removals are priced after a look. " + TAP, "Tree work, done safely",
    [["Pruning and crown work", "Dead wood out, crowns thinned and branches lifted off roofs and wires."],
     ["Felling", "Trees taken down in sections and cleared away."],
     ["Stumps and hedges", "Stumps ground out and tall hedges brought back down."]],
    [it("Small tree prune", "Up to about 5 m tall", 120, 60, 8, .17, "per tree"),
     it("Medium tree prune", "About 5 to 10 m tall", 280, 120, 20, .34, "per tree"),
     it("Large tree prune", "Over 10 m tall", 550, 240, 40, .5, "per tree"),
     it("Small tree felled", "Cut down and cleared, up to about 5 m", 250, 120, 30, .34, "per tree"),
     it("Stump grinding", "Ground below the surface", 100, 45, 10, .17, "per stump"),
     it("Hedge reduction", "Height and sides cut back", 60, 45, 8, .17, "per 5 m")])

# ---- clean (home_cleaning, cleaning_service). US: fairquote-kits house-cleaning ----
PRESETS[("clean", "US")] = preset(
    "$", 100, costs(US_COSTS, crew=1, wage=20, miles=10), ["Home spotless.", "Price up front."],
    "House cleaning", "home", ["clean or extra", "cleans and extras"],
    "Add a clean and watch the house light up", "What needs cleaning?",
    "Pick your home size, then add any extras. " + TAP, "Cleaning you can book in a minute",
    [["Regular cleaning", "Kitchens, bathrooms, floors and dusting on a schedule that suits you."],
     ["Deep cleans", "Baseboards, inside cabinets and the corners a regular clean skips."],
     ["Move-in and move-out", "Empty homes cleaned top to bottom, ovens and fridges included."]],
    [it("1 or 2 bedroom home", "Standard clean", 140, 150, 6, .5, "per visit"),
     it("3 bedroom home", "Standard clean", 180, 195, 8, .75, "per visit"),
     it("4 or more bedrooms", "Standard clean", 220, 240, 10, 1, "per visit"),
     it("Deep clean add-on", "On top of a standard clean", 110, 120, 6, .25, "per visit"),
     it("Inside oven", "Racks, glass and walls", 35, 30, 3, .13),
     it("Inside fridge", "Emptied, wiped and put back", 35, 25, 2, .13)])
PRESETS[("clean", "UK")] = preset(
    "£", 40, costs(UK_COSTS, crew=1, miles=8), ["Home spotless.", "Price up front."],
    "Domestic cleaning", "home", ["clean or extra", "cleans and extras"],
    "Add a clean and watch the house light up", "What needs cleaning?",
    "Tap plus for each hour or extra you need. " + TAP, "Cleaning you can book in a minute",
    [["Regular cleaning", "Kitchens, bathrooms, floors and dusting, weekly or fortnightly."],
     ["Deep cleans", "Skirting boards, inside cupboards and the corners a regular clean skips."],
     ["End of tenancy", "Empty homes cleaned top to bottom, ready for the inventory check."]],
    [it("Regular clean", "Weekly or fortnightly", 18, 60, 1, .13, "per hour"),
     it("One-off clean", "A single visit when you need it", 22, 60, 1, .13, "per hour"),
     it("Deep clean", "Kitchens and bathrooms in detail", 28, 60, 2, .13, "per hour"),
     it("End of tenancy clean", "A 1 or 2 bedroom home", 180, 360, 12, 1, "per home"),
     it("Oven clean", "Single oven, inside and out", 50, 60, 5, .25)])

# ---- carpet ----
PRESETS[("carpet", "US")] = preset(
    "$", 120, costs(US_COSTS, crew=1, wage=22, miles=16), ["Carpets fresh.", "Price up front."],
    "Carpet and upholstery cleaning", "home", ["room or item", "rooms and items"],
    "Add a room and watch the house light up", "What needs cleaning?",
    "Tap plus for each room or item. " + TAP, "Deep cleaning for soft floors and furniture",
    [["Carpets", "Hot water extraction that lifts the dirt a vacuum leaves behind."],
     ["Stairs and hallways", "The busiest carpet in the house, brought back."],
     ["Sofas and rugs", "Fabric sofas, chairs and area rugs cleaned in place."]],
    [it("Carpeted room", "Bedroom, living room or den", 50, 25, 3, .13, "per room"),
     it("Stairs", "One flight", 45, 25, 2, .13, "per flight"),
     it("Hallway", "Up to about 15 ft", 25, 12, 1, .13),
     it("Sofa", "Three-seat fabric sofa", 100, 45, 5, .13),
     it("Area rug", "Up to about 8 by 10 ft", 60, 25, 3, .13),
     it("Pet stain treatment", "Enzyme treatment before cleaning", 30, 10, 6, .13, "per room")])
PRESETS[("carpet", "UK")] = preset(
    "£", 60, costs(UK_COSTS, crew=1), ["Carpets fresh.", "Price up front."],
    "Carpet and upholstery cleaning", "home", ["room or item", "rooms and items"],
    "Add a room and watch the house light up", "What needs cleaning?",
    "Tap plus for each room or item. " + TAP, "Deep cleaning for carpets and sofas",
    [["Carpets", "Hot water extraction that lifts the dirt a vacuum leaves behind."],
     ["Stairs and landings", "The busiest carpet in the house, brought back."],
     ["Sofas and rugs", "Fabric sofas, armchairs and rugs cleaned in place."]],
    [it("Carpeted room", "Bedroom, lounge or dining room", 35, 25, 2, .13, "per room"),
     it("Stairs and landing", "One staircase", 40, 30, 2, .13),
     it("Hallway", "A standard hall", 20, 12, 1, .13),
     it("Sofa", "Three-seater fabric sofa", 60, 45, 3, .13),
     it("Rug", "Up to about 2 by 3 m", 30, 20, 2, .13),
     it("Stain treatment", "Pre-treatment for marks and pet stains", 15, 10, 3, .13, "per room")])

# ---- windows. US: fairquote-kits window-cleaning (per window). UK: per house, as a round is priced ----
PRESETS[("windows", "US")] = preset(
    "$", 120, costs(US_COSTS, crew=1, wage=22, miles=14), ["Windows gleam.", "Price up front."],
    "Window cleaning", "home", ["window or extra", "windows and extras"],
    "Add windows and watch the house light up", "How many windows?",
    "Tap plus once for each window. " + TAP, "Glass you can see through again",
    [["Outside and inside", "Every pane washed and squeegeed, frames and sills wiped."],
     ["Screens and tracks", "Screens washed and tracks cleared of grit."],
     ["Hard water stains", "Mineral spots polished off the glass."]],
    [it("Window, outside only", "A standard window", 6, 3, .15, .04, "per window", 40),
     it("Window, inside and out", "A standard window", 10, 6, .25, .04, "per window", 40),
     it("Large or picture window", "Inside and out", 16, 9, .4, .06, "per window", 40),
     it("Screen cleaning", "Washed and refitted", 3, 2, .1, .02, "per screen", 40),
     it("Track and sill detailing", "Grit and dead bugs cleared out", 4, 3, .1, .02, "per window", 40),
     it("Hard water stain removal", "Mineral spots polished off", 15, 10, 1.5, .04, "per window", 40)])
PRESETS[("windows", "UK")] = preset(
    "£", 12, costs(UK_COSTS, crew=1, miles=4), ["Windows gleam.", "Price up front."],
    "Window cleaning", "home", ["clean or extra", "cleans and extras"],
    "Add a clean and watch the house light up", "What needs cleaning?",
    "Pick your house type, then add any extras. " + TAP, "Glass you can see through again",
    [["Regular rounds", "Outside windows, frames and sills on a four or eight week round."],
     ["Conservatories", "Sides, doors and roofs washed down."],
     ["Inside glass", "Inside panes done on the same visit when you ask."]],
    [it("Terraced house", "Outside, front and back", 12, 20, .5, .5, "per clean"),
     it("Semi-detached house", "Outside, all round", 15, 25, .5, .75, "per clean"),
     it("Detached house", "Outside, all round", 22, 40, 1, 1, "per clean"),
     it("Conservatory", "Sides and doors", 10, 15, .5, .25),
     it("Inside as well", "Inside panes, same visit", 15, 30, .5, .25, "per house"),
     it("Conservatory roof", "Washed from a pole", 40, 45, 1, .25)])

# ---- gutter ----
PRESETS[("gutter", "US")] = preset(
    "$", 100, costs(US_COSTS, crew=1, wage=22), ["Gutters clear.", "Price up front."],
    "Gutter cleaning and small repairs", "home", ["job", "jobs"],
    "Add a job and watch the house light up", "What needs clearing?",
    "Pick your home, then add any extras. " + TAP, "Gutters that drain again",
    [["Gutter cleaning", "Leaves and sludge scooped out, then flushed to check the flow."],
     ["Downspouts", "Clogs cleared from the top so water runs away from the house."],
     ["Small repairs", "Sagging runs re-hung and leaking joints sealed."]],
    [it("Single-story home", "Gutters cleared and flushed", 120, 60, 5, .5, "per visit"),
     it("Two-story home", "Gutters cleared and flushed", 180, 90, 5, 1, "per visit"),
     it("Downspout unclog", "Cleared and flow tested", 25, 15, 1, .13),
     it("Gutter guard cleaning", "Guards lifted, cleaned and refitted", 60, 40, 2, .25, "per visit"),
     it("Small repair", "Re-hang or seal one section", 60, 30, 12, .13)])
PRESETS[("gutter", "UK")] = preset(
    "£", 50, costs(UK_COSTS, crew=1), ["Gutters clear.", "Price up front."],
    "Gutter clearing and small repairs", "home", ["job", "jobs"],
    "Add a job and watch the house light up", "What needs clearing?",
    "Pick your house type, then add any extras. " + TAP, "Gutters that drain again",
    [["Gutter clearing", "Moss, leaves and sludge vacuumed out from the ground."],
     ["Downpipes", "Blockages cleared so water runs away from the house."],
     ["Fascias and soffits", "uPVC washed back to white."]],
    [it("Terraced house", "Front and back gutters cleared", 50, 40, 2, .5, "per visit"),
     it("Semi-detached house", "All gutters cleared", 70, 55, 2, .75, "per visit"),
     it("Detached house", "All gutters cleared", 95, 80, 3, 1, "per visit"),
     it("Conservatory gutters", "Cleared on the same visit", 25, 20, 1, .13),
     it("Downpipe unblocked", "Cleared and flow tested", 15, 15, 1, .13),
     it("Fascia and soffit clean", "uPVC washed down", 60, 60, 3, .25, "per house")])

# ---- detail (auto_detailing). US: fairquote-kits mobile-car-detailing ----
PRESETS[("detail", "US")] = preset(
    "$", 80, costs(US_COSTS, crew=1, wage=22, miles=16), ["Car gleaming.", "Price up front."],
    "Mobile car detailing", "vehicle", ["service", "services"],
    "Add a service and watch the car come clean", "What needs detailing?",
    "Tap plus for each vehicle or extra. " + TAP, "Detailing that comes to you",
    [["Exterior", "Hand wash, wheels, tires and a coat of wax."],
     ["Interior", "Vacuumed, wiped, glass cleaned and fabric shampooed."],
     ["Full details", "Inside and out in one visit, at your home or work."]],
    [it("Exterior wash and wax", "Car", 80, 60, 6, .34, "per vehicle"),
     it("Interior detail", "Car", 110, 90, 7, .5, "per vehicle"),
     it("Full detail, car", "Inside and out", 180, 150, 12, 1, "per vehicle"),
     it("Full detail, SUV or truck", "Inside and out", 230, 195, 15, 1, "per vehicle"),
     it("Full detail, van or 3-row SUV", "Inside and out", 270, 230, 18, 1, "per vehicle"),
     it("Pet hair or heavy soil", "Add-on", 40, 35, 2, .17, "per vehicle")])
PRESETS[("detail", "UK")] = preset(
    "£", 25, costs(UK_COSTS, crew=1, miles=10), ["Car gleaming.", "Price up front."],
    "Mobile car valeting", "vehicle", ["service", "services"],
    "Add a service and watch the car come clean", "What needs valeting?",
    "Tap plus for each vehicle or extra. " + TAP, "Valeting that comes to you",
    [["Exterior", "Hand wash, wheels, tyres and a coat of wax."],
     ["Interior", "Vacuumed, wiped down, glass cleaned and seats shampooed."],
     ["Full valets", "Inside and out in one visit, at your home or work."]],
    [it("Exterior wash and wax", "Car", 25, 45, 2, .34, "per vehicle"),
     it("Mini valet", "Wash, vacuum and wipe-down", 40, 75, 3, .5, "per vehicle"),
     it("Full valet, car", "Inside and out", 70, 150, 5, 1, "per vehicle"),
     it("Full valet, 4x4 or van", "Inside and out", 90, 195, 6, 1, "per vehicle"),
     it("Machine polish", "Single stage, after a wash", 120, 240, 10, .5, "per vehicle"),
     it("Pet hair or heavy soiling", "Add-on", 20, 30, 1, .17, "per vehicle")])

# ---- handyman ----
PRESETS[("handyman", "US")] = preset(
    "$", 90, costs(US_COSTS, crew=1, wage=25), ["Jobs done.", "Price up front."],
    "Handyman repairs and odd jobs", "home", ["booking", "bookings"],
    "Add a job and watch the house light up", "What needs doing?",
    "Tap plus for each hour or job. Materials are extra. " + TAP, "The list you keep meaning to get to",
    [["Repairs", "Doors, drywall patches, caulking, leaky faucets and squeaks."],
     ["Hanging and mounting", "TVs, shelves, mirrors, curtain rods and pictures."],
     ["Assembly", "Flat-pack furniture, playsets and shelving built and placed."]],
    [it("Handyman time", "Most small repairs and odd jobs", 70, 60, 0, .13, "per hour"),
     it("Half day", "Up to 4 hours on site", 250, 240, 0, .5),
     it("Full day", "Up to 8 hours on site", 450, 480, 0, 1),
     it("TV wall mount", "Bracket fitted, TV hung, cables tidied", 120, 75, 5, .25),
     it("Furniture assembly", "One flat-pack item", 80, 60, 0, .25, "per item")])
PRESETS[("handyman", "UK")] = preset(
    "£", 40, costs(UK_COSTS, crew=1), ["Jobs done.", "Price up front."],
    "Handyman repairs and odd jobs", "home", ["booking", "bookings"],
    "Add a job and watch the house light up", "What needs doing?",
    "Tap plus for each hour or job. Materials are extra. " + TAP, "The list you keep meaning to get to",
    [["Repairs", "Doors, filling and patching, sealant, dripping taps and squeaks."],
     ["Hanging and mounting", "TVs, shelves, mirrors, curtain poles and pictures."],
     ["Assembly", "Flat-pack furniture and shelving built and put in place."]],
    [it("Handyman time", "Most small repairs and odd jobs", 35, 60, 0, .13, "per hour"),
     it("Half day", "Up to 4 hours on site", 120, 240, 0, .5),
     it("Full day", "Up to 8 hours on site", 220, 480, 0, 1),
     it("TV wall mounting", "Bracket fitted, TV hung, cables tidied", 60, 75, 3, .25),
     it("Flat-pack assembly", "One item", 40, 60, 0, .25, "per item")])

# ---- dogwalk (dog_walker, pet_sitting) ----
PRESETS[("dogwalk", "US")] = preset(
    "$", 20, costs(US_COSTS, crew=1, wage=18, miles=6), ["Happy dogs.", "Price up front."],
    "Dog walking and pet sitting", "pets", ["walk or visit", "walks and visits"],
    "Add a walk and watch the paw prints", "What does your pet need?",
    "Tap plus for each walk or visit. " + TAP, "Care for pets while you are out",
    [["Dog walks", "Half-hour and hour walks, solo or in a small group."],
     ["Drop-in visits", "Food, fresh water, a potty break and some company."],
     ["Pet sitting", "Overnight stays in your home so routines stay the same."]],
    [it("30 minute walk", "One dog", 20, 40, 0, .13, "per walk"),
     it("60 minute walk", "One dog", 30, 70, 0, .25, "per walk"),
     it("Extra dog", "Same home, same walk", 8, 0, 0, .13, "per walk"),
     it("Drop-in visit", "Food, water and a potty break", 22, 30, 0, .13, "per visit"),
     it("Overnight pet sitting", "In your home", 80, 120, 0, .5, "per night")])
PRESETS[("dogwalk", "UK")] = preset(
    "£", 10, costs(UK_COSTS, crew=1, miles=5), ["Happy dogs.", "Price up front."],
    "Dog walking and pet sitting", "pets", ["walk or visit", "walks and visits"],
    "Add a walk and watch the paw prints", "What does your pet need?",
    "Tap plus for each walk or visit. " + TAP, "Care for pets while you are out",
    [["Dog walks", "Half-hour and hour walks, solo or in a small group."],
     ["Pop-in visits", "Food, fresh water, a garden break and some company."],
     ["Pet sitting", "Overnight stays in your home so routines stay the same."]],
    [it("30 minute walk", "One dog", 10, 40, 0, .13, "per walk"),
     it("60 minute walk", "One dog", 14, 70, 0, .25, "per walk"),
     it("Extra dog", "Same home, same walk", 5, 0, 0, .13, "per walk"),
     it("Pop-in visit", "Puppies, cats and small pets", 10, 30, 0, .13, "per visit"),
     it("Overnight sitting", "In your home", 45, 120, 0, .5, "per night")])

# ---- pool ----
PRESETS[("pool", "US")] = preset(
    "$", 45, costs(US_COSTS, crew=1, wage=22, miles=10), ["Pool sparkling.", "Price up front."],
    "Pool cleaning and maintenance", "pool", ["job", "jobs"],
    "Add a job and watch the water clear", "What does the pool need?",
    "Tap plus for each visit or job. " + TAP, "Clear water without the chores",
    [["Weekly service", "Skimmed, brushed, vacuumed, tested and balanced."],
     ["Green pool recovery", "Shocked, brushed and filtered until you can see the floor again."],
     ["Openings and closings", "Covers, start-up and winterizing handled for you."]],
    [it("Weekly service visit", "Skim, brush, vacuum, test and balance", 45, 40, 8, .17, "per visit"),
     it("One-time clean", "For a pool that needs catching up", 150, 120, 20, .5),
     it("Green pool recovery", "Shock, brush and filter until clear", 350, 240, 90, 1),
     it("Filter clean", "Cartridge or DE", 90, 45, 5, .25),
     it("Pool opening", "Cover off, start-up and first balance", 300, 180, 40, .5),
     it("Pool closing", "Winterize and cover", 280, 180, 35, .5)])
PRESETS[("pool", "UK")] = preset(
    "£", 45, costs(UK_COSTS, crew=1, miles=14), ["Pool sparkling.", "Price up front."],
    "Pool and hot tub cleaning", "pool", ["job", "jobs"],
    "Add a job and watch the water clear", "What does the pool need?",
    "Tap plus for each visit or job. " + TAP, "Clear water without the chores",
    [["Regular service", "Skimmed, brushed, vacuumed, tested and balanced."],
     ["Green pool recovery", "Shocked, brushed and filtered until you can see the floor again."],
     ["Hot tubs", "Drained, cleaned, refilled and balanced."]],
    [it("Weekly service visit", "Skim, brush, vacuum, test and balance", 45, 45, 6, .17, "per visit"),
     it("One-off clean", "For a pool that needs catching up", 120, 120, 15, .5),
     it("Green pool recovery", "Shock, brush and filter until clear", 250, 240, 60, 1),
     it("Filter clean", "Cartridge or sand filter", 60, 45, 4, .25),
     it("Hot tub drain and clean", "Drained, cleaned, refilled and balanced", 90, 120, 10, .5),
     it("Spring opening", "Cover off, start-up and first balance", 200, 180, 30, .5)])

# ---- chimney ----
PRESETS[("chimney", "US")] = preset(
    "$", 150, costs(US_COSTS, crew=1, wage=24), ["Chimney swept.", "Price up front."],
    "Chimney sweeping and inspections", "home", ["job", "jobs"],
    "Add a job and watch the house light up", "What needs sweeping?",
    "Tap plus for each flue or job. " + TAP, "A safer fire this winter",
    [["Sweeping", "Flues brushed top to bottom with the soot vacuumed as we go."],
     ["Inspections", "A visual check of the flue, cap, crown and firebox."],
     ["Dryer vents and caps", "Lint cleared from dryer vents and new caps fitted."]],
    [it("Chimney sweep", "One flue, brushed and vacuumed", 180, 60, 5, .5, "per flue"),
     it("Safety inspection", "Visual check, top to bottom", 100, 40, 0, .25),
     it("Wood stove or insert", "Swept together with its liner", 200, 75, 5, .5),
     it("Dryer vent cleaning", "Lint cleared end to end", 120, 45, 3, .25),
     it("Chimney cap fitted", "Standard single-flue cap, supplied", 180, 45, 60, .25)])
PRESETS[("chimney", "UK")] = preset(
    "£", 60, costs(UK_COSTS, crew=1), ["Chimney swept.", "Price up front."],
    "Chimney sweeping", "home", ["job", "jobs"],
    "Add a job and watch the house light up", "What needs sweeping?",
    "Tap plus for each chimney or job. " + TAP, "A safer fire this winter",
    [["Open fires", "Swept with brush and vacuum, with sheets down to keep the room clean."],
     ["Wood burners", "Stove and liner swept and the baffle checked."],
     ["Nests and cowls", "Bird nests removed and cowls or bird guards fitted."]],
    [it("Open fire sweep", "One chimney, brushed and vacuumed", 60, 45, 2, .5, "per chimney"),
     it("Wood burner sweep", "Stove and liner", 65, 50, 2, .5, "per stove"),
     it("Extra chimney", "Swept on the same visit", 45, 35, 2, .25),
     it("Bird nest removal", "Cleared and taken away", 80, 60, 3, .25),
     it("Cowl or bird guard", "Supplied and fitted", 90, 45, 35, .25),
     it("Smoke test", "Checks the flue draws properly", 20, 15, 2, .13)])

# ---- pest ----
PRESETS[("pest", "US")] = preset(
    "$", 110, costs(US_COSTS, crew=1, wage=24), ["Pests gone.", "Price up front."],
    "Pest control", "home", ["treatment", "treatments"],
    "Add a treatment and watch the house light up", "What is the problem?",
    "Tap plus for each treatment. " + TAP, "Pests dealt with properly",
    [["General pests", "Ants, spiders, roaches and other common household pests."],
     ["Rodents", "Mice and rats baited, trapped and their entry points found."],
     ["Stinging insects", "Wasp and hornet nests treated and removed."]],
    [it("One-time treatment", "Ants, spiders, roaches and similar", 150, 60, 15, .5, "per visit"),
     it("Quarterly plan visit", "Inside and the outside perimeter", 110, 45, 12, .5, "per visit"),
     it("Wasp or hornet nest", "Treated and removed", 130, 40, 10, .25, "per nest"),
     it("Mouse or rat treatment", "First visit, baits and traps set", 200, 75, 25, .5),
     it("Follow-up visit", "Checks, re-baiting and removal", 80, 30, 8, .25, "per visit"),
     it("Mosquito yard treatment", "Yard and shrubs sprayed", 80, 30, 12, .25, "per visit")])
PRESETS[("pest", "UK")] = preset(
    "£", 60, costs(UK_COSTS, crew=1), ["Pests gone.", "Price up front."],
    "Pest control", "home", ["treatment", "treatments"],
    "Add a treatment and watch the house light up", "What is the problem?",
    "Tap plus for each treatment. " + TAP, "Pests dealt with properly",
    [["Wasps and insects", "Wasp nests, ants, fleas and other insects treated."],
     ["Mice and rats", "Baited, trapped and their entry points found."],
     ["Follow-ups", "Return visits until the problem has gone."]],
    [it("Wasp nest treatment", "Treated on one visit", 60, 30, 5, .25, "per nest"),
     it("Mice treatment", "Up to three visits", 120, 120, 15, .5),
     it("Rat treatment", "Up to three visits", 150, 135, 20, .5),
     it("Ant or insect treatment", "One visit", 70, 40, 8, .25),
     it("Bed bug treatment", "Two visits", 120, 90, 15, .25, "per room"),
     it("Follow-up visit", "Checks and re-baiting", 40, 30, 4, .13, "per visit")])

# ---- snow ----
PRESETS[("snow", "US")] = preset(
    "$", 50, costs(US_COSTS, crew=1, wage=22, miles=8), ["Snow cleared.", "Price up front."],
    "Snow plowing and shoveling", "snow", ["visit or extra", "visits and extras"],
    "Add a visit and watch the driveway clear", "What needs clearing?",
    "Tap plus for each visit you want priced. " + TAP, "Out of the driveway on time",
    [["Driveways", "Plowed or blown clear after each snowfall."],
     ["Walks and steps", "Shoveled by hand, right up to the door."],
     ["Ice control", "Salt or ice melt spread after clearing."]],
    [it("Driveway, up to 2 cars", "Plowed or blown clear", 50, 20, 2, .5, "per visit"),
     it("Driveway, 3 or 4 cars", "Plowed or blown clear", 75, 30, 3, 1, "per visit"),
     it("Walkway and steps", "Shoveled by hand", 25, 15, 0, .25, "per visit"),
     it("Salt or ice melt", "Spread after clearing", 20, 5, 8, .13, "per visit"),
     it("Heavy snowfall", "Add-on when it is over 8 inches", 25, 15, 1, .13, "per visit")])
PRESETS[("snow", "UK")] = preset(
    "£", 40, costs(UK_COSTS, crew=1, miles=8), ["Snow cleared.", "Price up front."],
    "Snow clearing and gritting", "snow", ["visit or extra", "visits and extras"],
    "Add a visit and watch the drive clear", "What needs clearing?",
    "Tap plus for each visit you want priced. " + TAP, "Out of the drive on time",
    [["Driveways", "Cleared after each snowfall."],
     ["Paths and steps", "Shovelled by hand, right up to the door."],
     ["Gritting", "Rock salt spread after clearing."]],
    [it("Driveway, up to 2 cars", "Cleared by hand or blower", 40, 30, 1, .5, "per visit"),
     it("Driveway, 3 or 4 cars", "Cleared by hand or blower", 60, 45, 2, 1, "per visit"),
     it("Paths and steps", "Shovelled by hand", 20, 15, 0, .25, "per visit"),
     it("Gritting", "Rock salt spread after clearing", 20, 5, 6, .13, "per visit"),
     it("Heavy snowfall", "Add-on when it is over 15 cm", 20, 15, 1, .13, "per visit")])

# ---- petwaste. US: fairquote-kits pet-waste-removal ----
PRESETS[("petwaste", "US")] = preset(
    "$", 15, costs(US_COSTS, crew=1, wage=20, miles=6), ["Yard scooped.", "Price up front."],
    "Pet waste removal", "pets", ["visit or extra", "visits and extras"],
    "Add a visit and watch the paw prints", "How often, how many dogs?",
    "Tap plus for each visit you want priced. " + TAP, "A clean yard without the chore",
    [["Regular scooping", "Weekly or every other week, the whole yard walked."],
     ["First cleanups", "Yards that have waited a while, cleared by the half hour."],
     ["Deodorizing", "Pet-safe treatment for patios, turf and kennel runs."]],
    [it("Weekly visit, 1 dog", "The whole yard walked", 18, 10, .5, .13, "per visit"),
     it("Weekly visit, 2 dogs", "The whole yard walked", 22, 12, .5, .13, "per visit"),
     it("Each extra dog", "On the same visit", 4, 3, 0, .13, "per visit"),
     it("Every-other-week visit", "The whole yard walked", 30, 18, .75, .13, "per visit"),
     it("One-time or first cleanup", "A yard that has waited a while", 45, 30, 2, .25, "per 30 min"),
     it("Deodorizer treatment", "Pet-safe spray", 12, 5, 3, .13, "per visit")])
PRESETS[("petwaste", "UK")] = preset(
    "£", 10, costs(UK_COSTS, crew=1, miles=5), ["Garden scooped.", "Price up front."],
    "Dog waste removal", "pets", ["visit or extra", "visits and extras"],
    "Add a visit and watch the paw prints", "How often, how many dogs?",
    "Tap plus for each visit you want priced. " + TAP, "A clean garden without the chore",
    [["Regular visits", "Weekly or fortnightly, the whole garden walked."],
     ["One-off clear-ups", "Gardens that have waited a while, cleared by the half hour."],
     ["Deodorising", "Pet-safe treatment for patios, artificial grass and runs."]],
    [it("Weekly visit, 1 dog", "The whole garden walked", 10, 10, .5, .13, "per visit"),
     it("Weekly visit, 2 dogs", "The whole garden walked", 13, 12, .5, .13, "per visit"),
     it("Each extra dog", "On the same visit", 3, 3, 0, .13, "per visit"),
     it("Fortnightly visit", "The whole garden walked", 16, 18, .5, .13, "per visit"),
     it("One-off clear-up", "A garden that has waited a while", 25, 30, 1, .25, "per 30 min"),
     it("Deodoriser treatment", "Pet-safe spray", 8, 5, 2, .13, "per visit")])

# ---- lights (holiday_decorating_service). US: fairquote-kits holiday-light-installation, per 10 ft ----
PRESETS[("lights", "US")] = preset(
    "$", 300, costs(US_COSTS, wage=24, miles=18), ["Lights up.", "Price up front."],
    "Holiday light installation", "home", ["item", "items"],
    "Add lights and watch the house light up", "What are we lighting?",
    "Each roofline tap adds 10 feet. " + TAP, "Hung, checked and taken down for you",
    [["Rooflines", "Clips, cord and bulbs fitted along the eaves and gables."],
     ["Trees and shrubs", "Trunks wrapped and bushes lit."],
     ["Takedown and storage", "Taken down after the holidays and boxed for next year."]],
    [it("Roofline, first story", "Clips, cord and bulbs", 60, 15, 12.5, .06, "per 10 ft", 30),
     it("Roofline, second story", "Clips, cord and bulbs", 80, 25, 12.5, .06, "per 10 ft", 30),
     it("Pathway or stake lights", "Along a path or bed", 50, 10, 10, .06, "per 10 ft", 30),
     it("Tree trunk wrap", "Trunk and lower branches", 85, 30, 18, .13, "per tree"),
     it("Shrub or bush", "Net or string lights", 30, 8, 7, .06),
     it("Takedown and storage", "After the holidays", 120, 60, 5, .13, "per job")])
PRESETS[("lights", "UK")] = preset(
    "£", 180, costs(UK_COSTS, miles=14), ["Lights up.", "Price up front."],
    "Christmas light installation", "home", ["item", "items"],
    "Add lights and watch the house light up", "What are we lighting?",
    "Each roofline tap adds 3 metres. " + TAP, "Hung, checked and taken down for you",
    [["Rooflines", "Clips, cable and bulbs fitted along the eaves and gables."],
     ["Trees and hedges", "Trunks wrapped and hedges lit."],
     ["Take-down and storage", "Taken down in January and boxed for next year."]],
    [it("Roofline, ground floor", "Clips, cable and bulbs", 35, 15, 8, .06, "per 3 m", 30),
     it("Roofline, first floor", "Clips, cable and bulbs", 45, 25, 8, .06, "per 3 m", 30),
     it("Path or lawn stake lights", "Along a path or border", 30, 10, 7, .06, "per 3 m", 30),
     it("Tree wrap", "Trunk and lower branches", 55, 30, 12, .13, "per tree"),
     it("Shrub or hedge", "Net or string lights", 20, 8, 5, .06),
     it("Take-down and storage", "In January", 80, 60, 3, .13, "per job")])

# ---- paint ----
PRESETS[("paint", "US")] = preset(
    "$", 300, costs(US_COSTS, crew=1, wage=25, miles=16), ["Fresh paint.", "Price up front."],
    "Interior painting", "home", ["room or item", "rooms and items"],
    "Add a room and watch the house light up", "What needs painting?",
    "Tap plus for each room or item. Paint is included. " + TAP, "Clean lines, no mess left behind",
    [["Walls", "Filled, sanded and given two coats."],
     ["Ceilings and trim", "Ceilings, baseboards, frames and doors."],
     ["Prep and cleanup", "Furniture covered, floors protected and everything put back."]],
    [it("Bedroom or small room", "Walls, two coats", 350, 300, 50, .25, "per room"),
     it("Living room or large room", "Walls, two coats", 550, 480, 80, .34, "per room"),
     it("Ceiling", "Two coats", 150, 120, 25, .13, "per room"),
     it("Trim and baseboards", "Sanded and painted", 120, 120, 15, .13, "per room"),
     it("Interior door", "Both sides", 75, 60, 8, .13)])
PRESETS[("paint", "UK")] = preset(
    "£", 150, costs(UK_COSTS, crew=1), ["Fresh paint.", "Price up front."],
    "Painting and decorating", "home", ["room or item", "rooms and items"],
    "Add a room and watch the house light up", "What needs painting?",
    "Tap plus for each room or item. Paint is included. " + TAP, "Clean lines, no mess left behind",
    [["Walls", "Filled, sanded and given two coats."],
     ["Ceilings and woodwork", "Ceilings, skirting boards, frames and doors."],
     ["Prep and tidy-up", "Furniture covered, floors protected and everything put back."]],
    [it("Bedroom or small room", "Walls, two coats", 220, 300, 35, .25, "per room"),
     it("Lounge or large room", "Walls, two coats", 320, 480, 55, .34, "per room"),
     it("Ceiling", "Two coats", 90, 120, 15, .13, "per room"),
     it("Woodwork", "Skirting, frames and sills", 90, 120, 10, .13, "per room"),
     it("Interior door", "Both sides", 45, 60, 5, .13),
     it("Hall, stairs and landing", "Walls, two coats", 450, 660, 70, .5)])

FAMILIES = sorted({f for f, _ in PRESETS})


def check():
    """Raise if a preset breaks the shape the page relies on. Called by the tests and by build_sites.py."""
    need = ("currency", "minimumCharge", "costs", "headline", "lede", "emptyNote", "calcTitle", "calcHint",
            "servicesTitle", "services", "items", "graphic", "examplePrices")
    for fam in set(TAX_TO_FAMILY.values()):
        for c in ("US", "UK"):
            assert (fam, c) in PRESETS, "no preset for %s %s" % (fam, c)
    for (fam, c), p in PRESETS.items():
        where = "%s %s" % (fam, c)
        for k in need:
            assert k in p, "%s: missing %s" % (where, k)
        assert p["examplePrices"] is True, where
        assert p["currency"] == ("$" if c == "US" else "£"), where
        assert p["graphic"] in GRAPHICS, where
        assert fam in THEMES, where
        assert len(p["headline"]) == 2 and all(len(h) <= 17 for h in p["headline"]), where
        assert "{town}" in p["lede"] and "{book}" in p["lede"], where
        assert len(p["services"]) == 3, where
        assert 4 <= len(p["items"]) <= 6, where
        for i in p["items"]:
            assert isinstance(i["price"], int) and 0 < i["price"] <= 1000, "%s: %s" % (where, i["label"])
            assert not i["hint"].endswith("."), "%s: %s" % (where, i["label"])
    return True


if __name__ == "__main__":
    check()
    for (fam, c), p in sorted(PRESETS.items()):
        print("%-9s %s  %-8s min %s%-4s %s" % (fam, c, p["graphic"], p["currency"], p["minimumCharge"],
              "; ".join("%s %s%s %s" % (i["label"], p["currency"], i["price"], i.get("per", "each")) for i in p["items"])))
    print(len(PRESETS), "presets,", len(FAMILIES), "families,", len(TAX_TO_FAMILY), "taxonomy names")
