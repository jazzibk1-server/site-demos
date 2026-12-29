#!/usr/bin/env python3
"""Builds one demo folder per lead. Run: python3 build.py"""
import json, os, re

UK_COSTS = dict(miles=16, crew=2, wage=13, perMile=0.6, speed=25, overheadPct=10, targetPct=30)
US_COSTS = dict(miles=20, crew=2, wage=18, perMile=0.7, speed=30, overheadPct=10, targetPct=30)

def it(label, hint, price, mins, material, load, per=None):
    d = dict(label=label, hint=hint, price=price, mins=mins, material=material, load=load)
    if per: d["per"] = per
    return d

PRESET = {
 ("clear","UK"): dict(
  currency="£", minimumCharge=60, costs=UK_COSTS,
  headline=["Rubbish gone.", "Price up front."],
  lede="House, garden and garage clearances in {town}. Build your price below, then book by WhatsApp or phone.",
  emptyNote="Add items and watch the van fill",
  calcTitle="What needs to go?", calcHint="Tap plus for each thing. Your price updates as you go.",
  servicesTitle="Clearances, big and small",
  services=[["House clearance","Single rooms to full properties, cleared and swept out."],
            ["Garden and garage","Green waste, sheds, old fencing and garage clear-outs."],
            ["Bulky items","Sofas, beds, mattresses, fridges and other large items."]],
  items=[it("Single item","Chair, mattress, small appliance",30,10,8,.05),
         it("Sofa or large item","Sofa, wardrobe, fridge-freezer",55,15,15,.12),
         it("Quarter van load","About 12 bin bags",90,25,25,.25),
         it("Half van load","A small room or shed",160,45,50,.5),
         it("Full van load","A garage or a flat",280,80,95,1)]),
 ("clear","US"): dict(
  currency="$", minimumCharge=95, costs=US_COSTS,
  headline=["Junk gone.", "Price up front."],
  lede="Junk removal and cleanouts in {town}. Build your price below, then book by text or phone.",
  emptyNote="Add items and watch the truck fill",
  calcTitle="What needs to go?", calcHint="Tap plus for each thing. Your price updates as you go.",
  servicesTitle="Cleanouts, big and small",
  services=[["Home cleanouts","Single rooms to whole houses, hauled off and swept out."],
            ["Garage and yard","Yard waste, sheds, old fencing and garage cleanouts."],
            ["Bulky items","Couches, mattresses, appliances and other heavy items."]],
  items=[it("Single item","Chair, mattress, small appliance",75,10,15,.05),
         it("Couch or large item","Couch, dresser, refrigerator",110,15,25,.12),
         it("Quarter truck load","About 12 trash bags",180,25,45,.25),
         it("Half truck load","A small room or shed",320,45,85,.5),
         it("Full truck load","A garage or an apartment",550,80,160,1)]),
 ("wash","UK"): dict(
  currency="£", minimumCharge=80, costs=dict(UK_COSTS, crew=1),
  headline=["Grime off.", "Price up front."],
  lede="Driveway, patio and exterior cleaning in {town}. Build your price below, then book by WhatsApp or phone.",
  emptyNote="Add an area and watch it come clean",
  calcTitle="What needs cleaning?", calcHint="Each tap adds about 10 m², roughly one parked car. Your price updates as you go.",
  servicesTitle="Outdoor surfaces, properly cleaned",
  services=[["Driveways","Block paving, tarmac and concrete, with weeds and moss lifted."],
            ["Patios and paths","Flags, slabs and steps brought back to their real colour."],
            ["Decking and walls","Timber decking, garden walls and render washed down."]],
  items=[it("Driveway","Block paving, tarmac or concrete",35,25,3,1,"per 10 m²"),
         it("Patio","Flags and slabs",35,25,3,1,"per 10 m²"),
         it("Paths and steps","Around the house",25,20,2,1,"per 10 m²"),
         it("Decking","Timber or composite",40,30,4,1,"per 10 m²")]),
 ("wash","US"): dict(
  currency="$", minimumCharge=120, costs=dict(US_COSTS, crew=1),
  headline=["Grime off.", "Price up front."],
  lede="Driveway, patio and house washing in {town}. Build your price below, then book by text or phone.",
  emptyNote="Add an area and watch it come clean",
  calcTitle="What needs cleaning?", calcHint="Each tap adds about 100 sq ft. Your price updates as you go.",
  servicesTitle="Outdoor surfaces, properly cleaned",
  services=[["Driveways and sidewalks","Concrete and pavers, with stains, mold and weeds lifted."],
            ["Patios and decks","Pavers, pool decks and timber brought back to their real color."],
            ["House washing","Siding, brick and fences washed down with low pressure."]],
  items=[it("Driveway","Concrete or pavers",25,15,3,1,"per 100 sq ft"),
         it("Patio or sidewalk","Pavers, slabs and paths",25,15,3,1,"per 100 sq ft"),
         it("Deck or fence","Timber or composite",35,20,4,1,"per 100 sq ft"),
         it("House siding","Vinyl, brick or stucco",30,15,5,1,"per 100 sq ft")]),
 ("move","UK"): dict(
  currency="£", minimumCharge=40, costs=dict(UK_COSTS, miles=20),
  headline=["One item or", "the whole house."],
  lede="Man and van moves and collections in {town}. Build your price below, then book by WhatsApp or phone.",
  emptyNote="Add items and watch the van fill",
  calcTitle="What are we moving?", calcHint="Tap plus for each thing. Your price updates as you go.",
  servicesTitle="Moves and collections",
  services=[["House and flat moves","Local moves loaded, carried and placed where you want them."],
            ["Single items","Sofas, beds, white goods and marketplace collections."],
            ["Clearances","Unwanted furniture and rubbish taken away."]],
  items=[it("Single item","Sofa, bed, washing machine",40,20,0,.1),
         it("A few items","Up to a quarter of the van",70,35,0,.25),
         it("Half van","A room or a small flat",120,60,0,.5),
         it("Full van","A one or two bed home",220,120,0,1),
         it("Extra helper","For heavy or awkward jobs",30,0,0,0,"per job")]),
}

def uk(n): d=re.sub(r"\D","",n); return "+44"+d[1:], "44"+d[1:]
def us(n): d=re.sub(r"\D","",n); return "+1"+d, None

# slug, name, town, country, trade, theme, phone, rating, reviews, cid, areas, overrides
LEADS = [
 ("clutter-busters","Clutter Busters Clearance","Doncaster","UK","clear","",       "07794 780525",5.0,111,"14338943217142499762",["Doncaster","Bentley","Armthorpe","Balby","Sprotbrough","Edenthorpe","Rossington","Conisbrough"],{}),
 ("man-with-a-van-doncaster","Man With A Van Service","Doncaster","UK","move","plum","07735 135977",5.0,44,"245734271918259100",["Doncaster","Balby","Bessacarr","Armthorpe","Bentley","Hatfield","Thorne","Mexborough"],{}),
 ("lsjv","LSJV Ltd","Wakefield","UK","clear","green",                              "07845 804902",5.0,13,"16420895599049644885",["Wakefield","Leeds","Ossett","Horbury","Castleford","Pontefract","Normanton"],{}),
 ("hubbards-waste","Hubbard's Waste & Rubbish Services","Wakefield","UK","clear","orange","07731 833294",5.0,12,"9382677670487090714",["Wakefield","Ossett","Horbury","Castleford","Pontefract","Normanton","Outwood"],{"vanName":"Hubbard's Waste"}),
 ("kingston-clearance","Kingston Clearance","Hull","UK","clear","sky",             "07551 950474",3.9,12,"14429540423252926820",["Hull","Hessle","Cottingham","Anlaby","Willerby","Hedon","Beverley"],{}),
 ("sm-removal-services","SM Removal Services","Wakefield","UK","move","green",     "07300 410435",5.0,6,"12136731471856353907",["Wakefield","Ossett","Horbury","Castleford","Pontefract","Normanton","Leeds"],{}),
 ("dannys-dirt-away","Danny's Dirt Away","Doncaster","UK","wash","teal",           "07872 414289",5.0,5,"5031463204547338231",["Doncaster","Intake","Armthorpe","Bessacarr","Bentley","Balby","Edenthorpe"],{}),
 ("hoyland-waste-removals","Hoyland Waste Removals","Barnsley","UK","clear","",    "07928 229396",5.0,4,"15549290740949766491",["Hoyland","Barnsley","Wombwell","Elsecar","Birdwell","Worsbrough","Chapeltown"],{}),
 ("tmd-exterior","TMD Exterior Solutions","Doncaster","UK","wash","sky",           "07545 232179",5.0,4,"235799402195357208",["Sprotbrough","Doncaster","Bentley","Scawsby","Balby","Warmsworth","Conisbrough"],{}),
 ("cjs-waste-solutions","CJ's Waste Solutions & Removal Services","Stoke-on-Trent","UK","clear","plum","07546 075756",5.0,2,"15103351184627157497",["Stoke-on-Trent","Hanley","Bucknall","Longton","Fenton","Burslem","Newcastle-under-Lyme"],{"vanName":"CJ's Waste Solutions"}),
 ("east-hull-waste","East Hull Waste Removals","Hull","UK","clear","orange",       "07376 978602",5.0,2,"9075874764787998900",["East Hull","Hull","Marfleet","Bilton","Hedon","Sutton-on-Hull","Bransholme"],{}),
 ("junk-nuts","Junk Nuts Junk Removal","Byron, GA","US","clear","orange",          "(833) 565-6887",5.0,61,"7579846485629258757",["Byron","Warner Robins","Macon","Centerville","Perry","Fort Valley","Bonaire"],{"vanName":"Junk Nuts"}),
 ("oklahoma-pressure-washing","Oklahoma Pressure Washing","Tulsa, OK","US","wash","teal","(918) 268-9266",5.0,56,"14302450366146078684",["Tulsa","Broken Arrow","Jenks","Bixby","Owasso","Sand Springs","Sapulpa"],{}),
 ("dayton-junk-hauling","Junk Removal & Trash Hauling","Dayton, OH","US","clear","green","(937) 321-2741",4.9,33,"13477077249152856755",["Dayton","Vandalia","Huber Heights","Kettering","Trotwood","Riverside","Englewood"],{"vanName":"Junk Removal & Hauling"}),
 ("georgia-pressure-washing","Georgia Pressure Washing","Macon, GA","US","wash","sky","(478) 390-5520",5.0,18,"8160083331890571996",["Macon","Warner Robins","Forsyth","Gray","Bolingbroke","Lizella","Byron"],{}),
 ("always-faithful-pressure-washing","Always Faithful Pressure Washing","Macon, GA","US","wash","plum","(478) 595-8751",5.0,18,"8227582354268351939",["Macon","Warner Robins","Forsyth","Gray","Bolingbroke","Lizella","Byron"],{}),
 ("pinnacle-pro-wash","Pinnacle Pro Wash","Macon, GA","US","wash","teal",          "(478) 733-0116",5.0,11,"4349537860328008712",["Macon","Byron","Warner Robins","Gray","Forsyth","Lizella","Centerville"],{}),
 ("halls-fast-track","Hall's Fast Track Junk Removal","Dayton, OH","US","clear","", "(937) 304-6999",5.0,9,"12404309363927401062",["Dayton","Vandalia","Huber Heights","Kettering","Trotwood","Riverside","Englewood"],{"vanName":"Hall's Fast Track"}),
 ("all-pro-junk-removal","All Pro Junk Removal","Tulsa, OK","US","clear","sky",    "(918) 346-5732",5.0,6,"12777877842424457811",["Tulsa","Broken Arrow","Jenks","Bixby","Owasso","Sand Springs","Sapulpa"],{}),
 ("shreveport-bossier-removal","Shreveport Bossier Removal","Shreveport, LA","US","clear","plum","(318) 532-8310",5.0,1,"14827644891980518034",["Shreveport","Bossier City","Haughton","Blanchard","Greenwood","Stonewall","Benton"],{"vanName":"Shreveport Bossier Removal"}),
]

PAGE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="robots" content="noindex">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{name} | {town}</title>
<meta name="description" content="{name}, {town}. Get an instant price online.">
<link rel="preload" href="../assets/fonts/bricolage.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="../assets/fonts/instrument.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="../assets/site.css">
</head>
<body>
<noscript>{name}, {town}. Call {phone}.</noscript>
<script>
// Everything about this business. Change prices and wording here.
window.BIZ = {biz};
</script>
<script src="../assets/site.js"></script>
</body>
</html>
"""

photos = json.load(open("photos.json")) if os.path.exists("photos.json") else {}

for slug,name,town,country,trade,theme,phone,rating,reviews,cid,areas,over in LEADS:
    p = PRESET[(trade,country)]
    dial, wa = uk(phone) if country=="UK" else us(phone)
    city = town.split(",")[0]
    biz = dict(name=name, town=town, country=country, trade=trade, theme=theme,
               phoneDisplay=phone, phoneDial=dial, whatsapp=wa,
               mapsUrl="https://maps.google.com/?cid="+cid, rating=rating, reviews=reviews,
               areas=areas, photos=photos.get(trade, []))
    biz.update({k:v for k,v in p.items()})
    biz["lede"] = p["lede"].format(town=city)
    biz["costs"] = dict(p["costs"])
    biz.update(over)
    os.makedirs(slug, exist_ok=True)
    html = PAGE.format(name=name.replace("&","&amp;"), town=town, phone=phone,
                       biz=json.dumps(biz, indent=2, ensure_ascii=False).replace("</","<\\/"))
    open(os.path.join(slug,"index.html"),"w").write(html)
print(len(LEADS),"sites built")
