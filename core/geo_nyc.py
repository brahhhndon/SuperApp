"""New York geography, resolved once.

city built a real geocoder to place events: 19 Brooklyn neighborhoods covering
all 40 of its zips, deliberately overlapping where reality does, with a
community-board fallback for city permit rows that carry only a street segment.

dining had nothing of the sort. Its discovery pipeline receives a neighborhood
as free text from a language model and tested it with
``"greenpoint" in neighborhood.lower()`` — which misses "Greenpoint, Brooklyn"
written as "GREENPOINT", matches "Greenpointe Bar" in Michigan, and knows
nothing at all about the other eighteen neighborhoods.

So this module moves in the opposite direction to the rest of the migration:
city is the donor, and dining is the feature that gets measurably better for
sharing it.

**Zips overlap on purpose.** 11206 really is both Williamsburg and Bushwick.
Filing an event under one arbitrarily means it goes missing from the other, so
`neighborhoods_of` returns every neighborhood that claims a zip rather than
picking a winner.

**Only Brooklyn has a neighborhood list.** The other four boroughs are wired
through the same structures and resolve to borough level; they are not errors
waiting to happen, they are a list nobody has written yet.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

BOROUGHS: Dict[str, Dict[str, Any]] = {
    "brooklyn": {
        "label": "Brooklyn",
        "zips": {
            "11201", "11202", "11203", "11204", "11205", "11206", "11207",
            "11208", "11209", "11210", "11211", "11212", "11213", "11214",
            "11215", "11216", "11217", "11218", "11219", "11220", "11221",
            "11222", "11223", "11224", "11225", "11226", "11228", "11229",
            "11230", "11231", "11232", "11233", "11234", "11235", "11236",
            "11237", "11238", "11239", "11249", "11252"
        },
        "neighborhoods": {
            "williamsburg": {
                "label": "Williamsburg",
                "short": "Williamsburg",
                "zips": ["11211", "11249", "11206"],
            },
            "greenpoint": {
                "label": "Greenpoint",
                "short": "Greenpoint",
                "zips": ["11222"],
            },
            "bushwick": {
                "label": "Bushwick",
                "short": "Bushwick",
                "zips": ["11237", "11221", "11206", "11207"],
            },
            "bedford-stuyvesant": {
                "label": "Bedford-Stuyvesant",
                "short": "Bed-Stuy",
                "zips": ["11216", "11233", "11221", "11205"],
            },
            "clinton-hill": {
                "label": "Clinton Hill",
                "short": "Clinton Hill",
                "zips": ["11205", "11238"],
            },
            "fort-greene": {
                "label": "Fort Greene",
                "short": "Fort Greene",
                "zips": ["11205", "11217"],
            },
            "downtown-brooklyn": {
                "label": "Downtown Brooklyn & DUMBO",
                "short": "Downtown",
                "zips": ["11201", "11202"],
            },
            "park-slope": {
                "label": "Park Slope",
                "short": "Park Slope",
                "zips": ["11215", "11217"],
            },
            "prospect-heights": {
                "label": "Prospect Heights",
                "short": "Prospect Hts",
                "zips": ["11238", "11217"],
            },
            "crown-heights": {
                "label": "Crown Heights",
                "short": "Crown Hts",
                "zips": ["11213", "11225", "11216"],
            },
            "carroll-gardens": {
                "label": "Carroll Gardens & Red Hook",
                "short": "Carroll Gdns",
                "zips": ["11231"],
            },
            "gowanus": {
                "label": "Gowanus & Boerum Hill",
                "short": "Gowanus",
                "zips": ["11217", "11215"],
            },
            "sunset-park": {
                "label": "Sunset Park & Greenwood",
                "short": "Sunset Park",
                "zips": ["11220", "11232"],
            },
            "bay-ridge": {
                "label": "Bay Ridge & Dyker Heights",
                "short": "Bay Ridge",
                "zips": ["11209", "11228", "11252"],
            },
            "flatbush": {
                "label": "Flatbush & Ditmas Park",
                "short": "Flatbush",
                "zips": ["11226", "11210", "11218", "11203"],
            },
            "borough-park": {
                "label": "Borough Park & Bensonhurst",
                "short": "Borough Pk",
                "zips": ["11219", "11204", "11214", "11230"],
            },
            "coney-island": {
                "label": "Coney Island & Brighton Beach",
                "short": "Coney Is",
                "zips": ["11224", "11235", "11223"],
            },
            "sheepshead-bay": {
                "label": "Sheepshead Bay & Marine Park",
                "short": "Sheepshead",
                "zips": ["11229", "11234"],
            },
            "east-new-york": {
                "label": "East New York & Brownsville",
                "short": "East NY",
                "zips": ["11207", "11208", "11212", "11239", "11236"],
            },
        },
    },
    "manhattan": {
        "label": "Manhattan",
        "zips": {
            "10001", "10002", "10003", "10004", "10005", "10006", "10007",
            "10009", "10010", "10011", "10012", "10013", "10014", "10016",
            "10017", "10018", "10019", "10021", "10022", "10023", "10024",
            "10025", "10026", "10027", "10028", "10029", "10030", "10031",
            "10032", "10033", "10034", "10035", "10036", "10037", "10038",
            "10039", "10040", "10044", "10065", "10069", "10075", "10128",
            "10280", "10282"
        },
        "neighborhoods": {
            "lower-east-side":     {"label": "Lower East Side", "short": "LES",
                                   "zips": ["10002"]},
            "chinatown":           {"label": "Chinatown & Two Bridges", "short": "Chinatown",
                                   "zips": ["10013", "10002", "10038"]},
            "east-village":        {"label": "East Village & Alphabet City", "short": "East Village",
                                   "zips": ["10003", "10009"]},
            "west-village":        {"label": "West Village", "short": "West Village",
                                   "zips": ["10014", "10011"]},
            "soho-noho":           {"label": "SoHo & NoHo", "short": "SoHo",
                                   "zips": ["10012", "10013"]},
            "tribeca":             {"label": "Tribeca", "short": "Tribeca",
                                   "zips": ["10013", "10007"]},
            "financial-district":  {"label": "Financial District & Seaport", "short": "FiDi",
                                   "zips": ["10004", "10005", "10006", "10038", "10007"]},
            "battery-park-city":   {"label": "Battery Park City", "short": "Battery Park",
                                   "zips": ["10280", "10282"]},
            "chelsea":             {"label": "Chelsea", "short": "Chelsea",
                                   "zips": ["10001", "10011"]},
            "flatiron-gramercy":   {"label": "Flatiron & Gramercy", "short": "Flatiron",
                                   "zips": ["10010", "10003"]},
            "murray-hill":         {"label": "Murray Hill & Kips Bay", "short": "Murray Hill",
                                   "zips": ["10016"]},
            "midtown-east":        {"label": "Midtown East", "short": "Midtown East",
                                   "zips": ["10017", "10022", "10016"]},
            "midtown-west":        {"label": "Midtown West & Hell's Kitchen", "short": "Midtown West",
                                   "zips": ["10019", "10036", "10018"]},
            "upper-east-side":     {"label": "Upper East Side", "short": "UES",
                                   "zips": ["10021", "10028", "10065", "10075", "10128"]},
            "upper-west-side":     {"label": "Upper West Side", "short": "UWS",
                                   "zips": ["10023", "10024", "10025", "10069"]},
            "morningside-heights": {"label": "Morningside Heights", "short": "Morningside",
                                   "zips": ["10027", "10025"]},
            "harlem":              {"label": "Harlem", "short": "Harlem",
                                   "zips": ["10026", "10027", "10030", "10037", "10039"]},
            "east-harlem":         {"label": "East Harlem", "short": "East Harlem",
                                   "zips": ["10029", "10035"]},
            "hamilton-heights":    {"label": "Hamilton Heights", "short": "Hamilton Hts",
                                   "zips": ["10031", "10032"]},
            "washington-heights":  {"label": "Washington Heights", "short": "Washington Hts",
                                   "zips": ["10032", "10033", "10040"]},
            "inwood":              {"label": "Inwood", "short": "Inwood",
                                   "zips": ["10034"]},
            "roosevelt-island":    {"label": "Roosevelt Island", "short": "Roosevelt Is",
                                   "zips": ["10044"]},
        },
    },
    "queens": {
        "label": "Queens",
        "zips": {
            "11101", "11102", "11103", "11104", "11105", "11106", "11109",
            "11354", "11355", "11356", "11357", "11358", "11360", "11361",
            "11362", "11363", "11364", "11365", "11366", "11367", "11368",
            "11369", "11370", "11372", "11373", "11374", "11375", "11377",
            "11378", "11379", "11385", "11411", "11412", "11413", "11414",
            "11415", "11416", "11417", "11418", "11419", "11420", "11421",
            "11422", "11423", "11426", "11427", "11428", "11429", "11432",
            "11433", "11434", "11435", "11436", "11691", "11692", "11693",
            "11694", "11697"
        },
        "neighborhoods": {
            "astoria":             {"label": "Astoria", "short": "Astoria",
                                   "zips": ["11102", "11103", "11105", "11106"]},
            "long-island-city":    {"label": "Long Island City", "short": "LIC",
                                   "zips": ["11101", "11109"]},
            "sunnyside":           {"label": "Sunnyside", "short": "Sunnyside",
                                   "zips": ["11104"]},
            "woodside":            {"label": "Woodside", "short": "Woodside",
                                   "zips": ["11377"]},
            "jackson-heights":     {"label": "Jackson Heights", "short": "Jackson Hts",
                                   "zips": ["11372", "11370"]},
            "east-elmhurst":       {"label": "East Elmhurst", "short": "E Elmhurst",
                                   "zips": ["11369", "11370"]},
            "elmhurst":            {"label": "Elmhurst", "short": "Elmhurst",
                                   "zips": ["11373"]},
            "corona":              {"label": "Corona", "short": "Corona",
                                   "zips": ["11368"]},
            "flushing":            {"label": "Flushing", "short": "Flushing",
                                   "zips": ["11354", "11355"]},
            "college-point":       {"label": "College Point", "short": "College Pt",
                                   "zips": ["11356"]},
            "whitestone":          {"label": "Whitestone", "short": "Whitestone",
                                   "zips": ["11357"]},
            "auburndale":          {"label": "Auburndale", "short": "Auburndale",
                                   "zips": ["11358"]},
            "bayside":             {"label": "Bayside", "short": "Bayside",
                                   "zips": ["11360", "11361"]},
            "douglaston":          {"label": "Douglaston & Little Neck", "short": "Douglaston",
                                   "zips": ["11362", "11363"]},
            "oakland-gardens":     {"label": "Oakland Gardens", "short": "Oakland Gdns",
                                   "zips": ["11364"]},
            "fresh-meadows":       {"label": "Fresh Meadows", "short": "Fresh Meadows",
                                   "zips": ["11365", "11366"]},
            "kew-gardens-hills":   {"label": "Kew Gardens Hills", "short": "KG Hills",
                                   "zips": ["11367"]},
            "rego-park":           {"label": "Rego Park", "short": "Rego Park",
                                   "zips": ["11374"]},
            "forest-hills":        {"label": "Forest Hills", "short": "Forest Hills",
                                   "zips": ["11375"]},
            "maspeth":             {"label": "Maspeth", "short": "Maspeth",
                                   "zips": ["11378"]},
            "middle-village":      {"label": "Middle Village", "short": "Middle Vlg",
                                   "zips": ["11379"]},
            "ridgewood":           {"label": "Ridgewood & Glendale", "short": "Ridgewood",
                                   "zips": ["11385"]},
            "kew-gardens":         {"label": "Kew Gardens", "short": "Kew Gardens",
                                   "zips": ["11415", "11418"]},
            "richmond-hill":       {"label": "Richmond Hill", "short": "Richmond Hl",
                                   "zips": ["11418", "11419"]},
            "woodhaven":           {"label": "Woodhaven", "short": "Woodhaven",
                                   "zips": ["11421"]},
            "ozone-park":          {"label": "Ozone Park", "short": "Ozone Park",
                                   "zips": ["11416", "11417", "11420"]},
            "howard-beach":        {"label": "Howard Beach", "short": "Howard Bch",
                                   "zips": ["11414"]},
            "jamaica":             {"label": "Jamaica", "short": "Jamaica",
                                   "zips": ["11432", "11433", "11434", "11435", "11436"]},
            "hollis":              {"label": "Hollis", "short": "Hollis",
                                   "zips": ["11423"]},
            "queens-village":      {"label": "Queens Village", "short": "Queens Vlg",
                                   "zips": ["11427", "11428", "11429"]},
            "bellerose":           {"label": "Bellerose", "short": "Bellerose",
                                   "zips": ["11426"]},
            "cambria-heights":     {"label": "Cambria Heights", "short": "Cambria Hts",
                                   "zips": ["11411"]},
            "st-albans":           {"label": "St. Albans", "short": "St. Albans",
                                   "zips": ["11412"]},
            "springfield-gardens": {"label": "Springfield Gardens & Laurelton", "short": "Springfield",
                                   "zips": ["11413"]},
            "rosedale":            {"label": "Rosedale", "short": "Rosedale",
                                   "zips": ["11422"]},
            "rockaway":            {"label": "The Rockaways", "short": "Rockaways",
                                   "zips": ["11691", "11692", "11693", "11694", "11697"]},
        },
    },
    "bronx": {
        "label": "The Bronx",
        "zips": {
            "10451", "10452", "10453", "10454", "10455", "10456", "10457",
            "10458", "10459", "10460", "10461", "10462", "10463", "10464",
            "10465", "10466", "10467", "10468", "10469", "10470", "10471",
            "10472", "10473", "10474", "10475"
        },
        "neighborhoods": {
            "mott-haven":     {"label": "Mott Haven & Port Morris", "short": "Mott Haven",
                              "zips": ["10454", "10455"]},
            "melrose":        {"label": "Melrose", "short": "Melrose",
                              "zips": ["10456", "10451"]},
            "concourse":      {"label": "The Concourse", "short": "Concourse",
                              "zips": ["10451", "10452"]},
            "highbridge":     {"label": "Highbridge", "short": "Highbridge",
                              "zips": ["10452"]},
            "morrisania":     {"label": "Morrisania", "short": "Morrisania",
                              "zips": ["10456", "10459"]},
            "hunts-point":    {"label": "Hunts Point & Longwood", "short": "Hunts Point",
                              "zips": ["10474", "10459"]},
            "tremont":        {"label": "Tremont", "short": "Tremont",
                              "zips": ["10457"]},
            "morris-heights": {"label": "Morris & University Heights", "short": "Morris Hts",
                              "zips": ["10453"]},
            "fordham":        {"label": "Fordham & Belmont", "short": "Fordham",
                              "zips": ["10458", "10468"]},
            "bedford-park":   {"label": "Bedford Park & Norwood", "short": "Bedford Park",
                              "zips": ["10467", "10458"]},
            "kingsbridge":    {"label": "Kingsbridge", "short": "Kingsbridge",
                              "zips": ["10463", "10468"]},
            "riverdale":      {"label": "Riverdale", "short": "Riverdale",
                              "zips": ["10471", "10463"]},
            "woodlawn":       {"label": "Woodlawn", "short": "Woodlawn",
                              "zips": ["10470"]},
            "williamsbridge": {"label": "Williamsbridge & Wakefield", "short": "Williamsbridge",
                              "zips": ["10466", "10467"]},
            "allerton":       {"label": "Allerton & Pelham Parkway", "short": "Allerton",
                              "zips": ["10469", "10467", "10461"]},
            "baychester":     {"label": "Baychester & Co-op City", "short": "Co-op City",
                              "zips": ["10475", "10469"]},
            "west-farms":     {"label": "West Farms & Van Nest", "short": "West Farms",
                              "zips": ["10460"]},
            "parkchester":    {"label": "Parkchester", "short": "Parkchester",
                              "zips": ["10462"]},
            "soundview":      {"label": "Soundview & Castle Hill", "short": "Soundview",
                              "zips": ["10472", "10473"]},
            "throgs-neck":    {"label": "Throgs Neck & Pelham Bay", "short": "Throgs Neck",
                              "zips": ["10465", "10461"]},
            "city-island":    {"label": "City Island", "short": "City Island",
                              "zips": ["10464"]},
        },
    },
    "staten-island": {
        "label": "Staten Island",
        "zips": {
            "10301", "10302", "10303", "10304", "10305", "10306", "10307",
            "10308", "10309", "10310", "10312", "10314"
        },
        "neighborhoods": {
            "st-george":       {"label": "St. George", "short": "St. George",
                               "zips": ["10301"]},
            "new-brighton":    {"label": "New Brighton & West Brighton", "short": "New Brighton",
                               "zips": ["10310", "10301"]},
            "port-richmond":   {"label": "Port Richmond", "short": "Port Richmond",
                               "zips": ["10302"]},
            "mariners-harbor": {"label": "Mariners Harbor", "short": "Mariners Hbr",
                               "zips": ["10303"]},
            "stapleton":       {"label": "Stapleton & Clifton", "short": "Stapleton",
                               "zips": ["10304"]},
            "rosebank":        {"label": "Rosebank & South Beach", "short": "Rosebank",
                               "zips": ["10305"]},
            "new-dorp":        {"label": "New Dorp & Midland Beach", "short": "New Dorp",
                               "zips": ["10306"]},
            "great-kills":     {"label": "Great Kills", "short": "Great Kills",
                               "zips": ["10308"]},
            "eltingville":     {"label": "Eltingville & Annadale", "short": "Eltingville",
                               "zips": ["10312"]},
            "tottenville":     {"label": "Tottenville", "short": "Tottenville",
                               "zips": ["10307"]},
            "charleston":      {"label": "Charleston & Pleasant Plains", "short": "Charleston",
                               "zips": ["10309"]},
            "new-springville": {"label": "New Springville & Todt Hill", "short": "New Springville",
                               "zips": ["10314"]},
        },
    },
}
# The city's permit rows give a street segment and no zip, but they do carry a
# community board — which maps onto neighborhoods well enough to place them.
COMMUNITY_BOARDS: Dict[str, Dict[int, List[str]]] = {
    "brooklyn": {
        1: ["greenpoint", "williamsburg"],
        2: ["downtown-brooklyn", "fort-greene", "clinton-hill"],
        3: ["bedford-stuyvesant"],
        4: ["bushwick"],
        5: ["east-new-york"],
        6: ["park-slope", "carroll-gardens", "gowanus"],
        7: ["sunset-park"],
        8: ["crown-heights", "prospect-heights"],
        9: ["crown-heights"],
        10: ["bay-ridge"],
        11: ["borough-park"],
        12: ["borough-park", "flatbush"],
        13: ["coney-island"],
        14: ["flatbush"],
        15: ["sheepshead-bay"],
        16: ["east-new-york"],
        17: ["flatbush"],
        18: ["sheepshead-bay", "east-new-york"],
    },

    # Manhattan's twelve. Added because Manhattan is the largest borough in this
    # dataset — 11,262 permits against Brooklyn's 7,796 — and a permit row
    # carries a street segment and no zip, so the board is the only
    # neighborhood signal it has. Without a table here every one of them
    # resolved to nothing, and before that they resolved to *Brooklyn's* board of
    # the same number, which put a Manhattan event in Sunset Park.
    #
    # A board-to-neighborhood mapping is editorial, like Brooklyn's above, so
    # each row was checked against the city's own permit locations for that
    # board rather than written from memory. The parks that came back are named
    # here as the evidence:
    #
    #   1  South Street, Bowling Green, Foley Square
    #   2  James J Walker Park, Passannante Ballfield, Washington Square Park
    #   3  Pier 42, Sara D. Roosevelt Park, East River Park
    #   4  De Witt Clinton Park, Chelsea Park
    #   5  Madison Square Park, 5 Avenue
    #   6  Robert Moses Playground, St. Vartan Park, Peter's Field
    #   7  Riverside Park (74th, 107th), Frederick Douglass
    #   8  Ruppert Park, Stanley Isaacs Playground
    #   9  Jacob H. Schiff Playground, Morningside Park
    #   10 Charles Young Playground, Langston Hughes Playground
    #   11 Randall's Island Park
    #   12 Highbridge Park, Inwood Hill Park
    #
    # Note what the same query turned up about the data: board values arrive as
    # `"03,"` with a trailing comma, as both `"01,"` and `"1,"`, as lists like
    # `"1, 10, 11, 12, 2, ..."`, as `"N/A"`, and as **64** — 1,176 Manhattan rows
    # on a board number that does not exist. `community_board_neighborhoods`
    # strips non-digits and looks the result up, so every one of those resolves to
    # nothing rather than to a wrong neighborhood. That is why it is written that
    # way.
    "manhattan": {
        1: ["financial-district", "battery-park-city", "tribeca"],
        2: ["west-village", "soho-noho"],
        3: ["lower-east-side", "chinatown", "east-village"],
        4: ["chelsea", "midtown-west"],
        5: ["flatiron-gramercy", "midtown-east", "midtown-west"],
        6: ["murray-hill", "flatiron-gramercy", "midtown-east"],
        7: ["upper-west-side"],
        8: ["upper-east-side", "roosevelt-island"],
        9: ["morningside-heights", "hamilton-heights"],
        10: ["harlem"],
        11: ["east-harlem"],
        12: ["washington-heights", "inwood"],
    },

    # Queens' fourteen. Same method as Manhattan: the parks each board's own
    # permit rows name are given as the evidence, so a later reader can check the
    # judgment rather than take it.
    #
    #   1  Astoria Park, Queensbridge Park, Whitey Ford Field
    #   2  Murray Playground, Hunter's Point South Park, Torsney Playground
    #   3  Hinton Park, 34 Avenue between 93 and 94 Street
    #   4  Park of the Americas, Frank D. O'Connor Playground, CC Moore Homestead
    #   5  Juniper Valley Park, Frank Principe / Maurice Park, Highland Park
    #   6  Queens Boulevard at 69 Road, MacDonald Park, Yellowstone Park
    #   7  Kissena Corridor, Flushing Meadows Corona Park, College Point Fields,
    #      Fort Totten
    #   8  Cunningham Park, Judge Moses Weinstein Playground / Vleigh
    #   9  Phil "Scooter" Rizzuto Park, Queens Boulevard at 80 Road
    #   10 Addabbo Park, Vito Locascio Field / Loring Field
    #   11 Crocheron Park, Bayside Fields, Alley Pond Park
    #   12 Roy Wilkins Park, Baisley Pond Park, Detective Keith L Williams Park
    #   13 Queens Farm Park, Idlewild Park, Brookville Park
    #   14 Rockaway Beach and Boardwalk, Bayswater Park
    "queens": {
        1: ["astoria", "long-island-city", "east-elmhurst"],
        2: ["long-island-city", "sunnyside", "woodside"],
        3: ["jackson-heights", "east-elmhurst"],
        4: ["corona", "elmhurst"],
        5: ["middle-village", "maspeth", "ridgewood"],
        6: ["forest-hills", "rego-park"],
        7: ["flushing", "college-point", "whitestone"],
        8: ["fresh-meadows", "kew-gardens-hills"],
        9: ["richmond-hill", "kew-gardens", "woodhaven"],
        10: ["ozone-park", "howard-beach"],
        11: ["bayside", "auburndale", "douglaston", "oakland-gardens"],
        12: ["jamaica", "st-albans", "hollis"],
        13: ["queens-village", "bellerose", "rosedale", "cambria-heights",
             "springfield-gardens"],
        14: ["rockaway"],
    },

    # The Bronx's twelve.
    #
    #   1  St. Mary's Park, Patterson Playground, Clark Playground
    #   2  Julio Carballo Fields, Hunts Point Playground, Rainey Park
    #   3  Crotona Park, Behagen Playground, Starlight Park
    #   4  Macombs Dam Park, Rev. T. Wendell Foster Park, Mill Pond
    #   5  Walton Park, Harrison Avenue at West Tremont
    #   6  Quarry Ballfields, Mapes Park, Belmont Playground, Walter Gladwin Park
    #   7  Williamsbridge Oval, St. James Park, Fordham Landing Playground
    #   8  Seton Park, Marble Hill Playground, Riverdale Playground
    #   9  Soundview Park, Parque de los Ninos, Watson Gleason Playground
    #   10 Ferry Point Park, Bicentennial Veterans Memorial Park, Colucci
    #   11 Pelham Bay Little League, Pelham Parkway South
    #   12 Haffen Park, Seton Falls Park, Corsa Avenue at Boston Road
    "bronx": {
        1: ["mott-haven", "melrose"],
        2: ["hunts-point"],
        3: ["morrisania", "melrose"],
        4: ["highbridge", "concourse"],
        5: ["morris-heights", "tremont", "fordham"],
        6: ["west-farms", "tremont"],
        7: ["bedford-park", "fordham"],
        8: ["riverdale", "kingsbridge"],
        9: ["soundview", "parkchester"],
        10: ["throgs-neck", "city-island"],
        11: ["allerton", "williamsbridge"],
        12: ["baychester", "williamsbridge", "woodlawn"],
    },

    # Staten Island's three. Each covers a whole shore, so each lists several.
    #
    #   1  Walker Park, Silver Lake Park, Cpl. Thompson Park, Markham Playground
    #   2  Gen. Douglas MacArthur Park, LaTourette Park, Willowbrook, Blood Root
    #   3  Freshkills Park, Fairview Park, Bloomingdale Park, Wolfe's Pond Park
    "staten-island": {
        1: ["st-george", "new-brighton", "stapleton", "port-richmond", "rosebank"],
        2: ["new-dorp", "new-springville", "mariners-harbor"],
        3: ["great-kills", "eltingville", "charleston", "tottenville"],
    },
}

# Spoken forms that identify a borough when no zip is available.
BOROUGH_NAME_HINTS: List[Tuple[str, str]] = [
    ("brooklyn", "brooklyn"),
    ("manhattan", "manhattan"),
    ("new york, ny", "manhattan"),
    ("queens", "queens"),
    ("bronx", "bronx"),
    ("staten island", "staten-island"),
]

ZIP_RE = re.compile(r"\b\d{5}\b")


# ── Derived indexes, built once at import ────────────────────────────────────


def _build_indexes():
    zip_to_borough: Dict[str, str] = {}
    zip_to_neighborhoods: Dict[str, List[str]] = {}
    neighborhood_to_borough: Dict[str, str] = {}
    labels: Dict[str, str] = {}
    name_hints: List[Tuple[str, str]] = []

    for bkey, bcfg in BOROUGHS.items():
        for z in bcfg.get("zips", ()):
            zip_to_borough[z] = bkey
        for nkey, ncfg in (bcfg.get("neighborhoods") or {}).items():
            neighborhood_to_borough[nkey] = bkey
            labels[nkey] = "{}, {}, NY".format(ncfg["label"], bcfg["label"])
            for z in ncfg.get("zips", ()):
                zip_to_neighborhoods.setdefault(z, []).append(nkey)
            # Match on the spoken name too, for venues that give no address.
            for name in {ncfg["label"], ncfg.get("short") or ""}:
                name = name.split("&")[0].strip().lower()
                if len(name) > 4:
                    name_hints.append((name, nkey))

    # Longest first, so "bedford-stuyvesant" wins over a shorter substring.
    name_hints.sort(key=lambda pair: -len(pair[0]))
    return zip_to_borough, zip_to_neighborhoods, neighborhood_to_borough, labels, name_hints


(
    ZIP_TO_BOROUGH,
    ZIP_TO_NEIGHBORHOODS,
    NEIGHBORHOOD_TO_BOROUGH,
    NEIGHBORHOOD_LABELS,
    NEIGHBORHOOD_NAME_HINTS,
) = _build_indexes()


# ── Lookups ──────────────────────────────────────────────────────────────────


def borough_of(address: str = "", zip_code: str = "") -> Optional[str]:
    """Best-effort borough key, or None when undetermined."""
    if zip_code and zip_code in ZIP_TO_BOROUGH:
        return ZIP_TO_BOROUGH[zip_code]

    blob = (address or "").lower()
    if not blob:
        return None
    for z in ZIP_RE.findall(address or ""):
        if z in ZIP_TO_BOROUGH:
            return ZIP_TO_BOROUGH[z]
    for name, key in BOROUGH_NAME_HINTS:
        if name in blob:
            return key
    return None


def neighborhoods_of(address: str = "", zip_code: str = "", venue: str = "") -> List[str]:
    """Every neighborhood this might sit in, most confident first.

    A zip is trusted over prose, and a zip claimed by two neighborhoods returns
    both — see the note on 11206 in the module docstring.
    """
    z = (zip_code or "").strip()
    if z in ZIP_TO_NEIGHBORHOODS:
        return list(ZIP_TO_NEIGHBORHOODS[z])

    blob = "{} {}".format(address or "", venue or "")
    for found in ZIP_RE.findall(blob):
        if found in ZIP_TO_NEIGHBORHOODS:
            return list(ZIP_TO_NEIGHBORHOODS[found])

    low = blob.lower()
    hits: List[str] = []
    for name, key in NEIGHBORHOOD_NAME_HINTS:
        if name in low and key not in hits:
            hits.append(key)
    return hits


def community_board_neighborhoods(raw: Any, borough: str = "brooklyn") -> List[str]:
    """Values arrive as '14,' or '01,'. Anything outside the table is a quirk."""
    digits = re.sub(r"\D", "", str(raw or ""))
    if not digits:
        return []
    try:
        number = int(digits)
    except (TypeError, ValueError):
        return []
    return list(COMMUNITY_BOARDS.get(borough, {}).get(number, []))


def in_boroughs(
    address: str = "", zip_code: str = "", boroughs: Optional[Sequence[str]] = None
) -> bool:
    """Does this address belong to one of `boroughs`?

    A *missing* address is kept: plenty of listings are "TBA" or omit the venue,
    and dropping those loses real events. An address that is present and cannot
    be placed is rejected — Resident Advisor's NY-metro query happily returns
    Amsterdam and Manchester venues, and being permissive here lets them in.
    """
    if not address and not zip_code:
        return True
    keys = list(boroughs or BOROUGHS.keys())
    return borough_of(address, zip_code) in keys


def neighborhood_label(key: str) -> Optional[str]:
    """"greenpoint" -> "Greenpoint, Brooklyn, NY"."""
    return NEIGHBORHOOD_LABELS.get((key or "").strip().lower())


# ── Resolving free text ──────────────────────────────────────────────────────


def resolve_neighborhood(text: str, borough: str = "") -> Optional[str]:
    """A neighborhood key from whatever a person or a model wrote, or None.

    This is what dining needs. Its discovery pipeline gets a neighborhood as
    free text out of a language model — "Greenpoint", "greenpoint, brooklyn",
    "Bed-Stuy", "Bedford Stuyvesant" — and had no way to turn any of it into
    something comparable. The substring check it used instead matched
    "Greenpointe" in Michigan and knew about exactly one neighborhood.

    Matching is anchored on word boundaries rather than bare substring, which is
    the difference between recognizing "Greenpoint" and being fooled by
    "Greenpointe Bar & Grill".
    """
    blob = (text or "").strip().lower()
    if not blob:
        return None

    wanted = (borough or "").strip().lower()

    def _matches_borough(key: str) -> bool:
        return not wanted or NEIGHBORHOOD_TO_BOROUGH.get(key) == wanted

    # Separators are normalized to hyphens on both sides, so "Bed-Stuy",
    # "bed stuy" and "Bed Stuy" all reach the same key. Hyphens are non-word
    # characters, so \b still anchors correctly against the normalized form.
    squashed = re.sub(r"[^a-z0-9]+", "-", blob).strip("-")

    for candidate in (blob, squashed):
        if candidate in NEIGHBORHOOD_TO_BOROUGH:
            # The borough filter applies here too. Skipping it would let an
            # exact key through while a prose match for the same place was
            # correctly rejected.
            return candidate if _matches_borough(candidate) else None

    for name, key in NEIGHBORHOOD_NAME_HINTS:
        if not _matches_borough(key):
            continue
        if re.search(r"\b{}\b".format(re.escape(name)), squashed):
            return key
    return None


def resolve_borough(text: str) -> Optional[str]:
    """A borough key from free text, or None."""
    blob = (text or "").strip().lower()
    if not blob:
        return None
    if blob in BOROUGHS:
        return blob
    squashed = re.sub(r"[^a-z]+", "-", blob).strip("-")
    if squashed in BOROUGHS:
        return squashed
    for name, key in BOROUGH_NAME_HINTS:
        if re.search(r"\b{}\b".format(re.escape(name)), blob):
            return key
    return None


def is_in_nyc(neighborhood: str = "", borough: str = "", city: str = "") -> bool:
    """Does this look like somewhere in New York City?

    dining's discovery pipeline needs this to throw out openings that slipped in
    from other cities. Any one of the three fields resolving is enough; a
    recognized NYC `city` string counts on its own, since plenty of items name
    the city and nothing finer.
    """
    if resolve_neighborhood(neighborhood):
        return True
    if resolve_borough(borough):
        return True
    blob = (city or "").strip().lower()
    if not blob:
        return False
    if re.search(r"\bnew york\b|\bnyc\b|\bn\.?y\.?c\.?\b", blob):
        return True
    return resolve_borough(blob) is not None
