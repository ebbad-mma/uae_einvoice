"""UN/ECE Recommendation 20 codes for ERPNext's standard UOM names.

Seeded into UOM.uae_unece_code on install and migrate, but only where the field is
empty, so codes a user has set are never overwritten. Only units with an unambiguous
Rec 20 code are listed; anything else is left for the user to fill in, and sending is
blocked until they do. tests/test_codelists.py checks every value against the PINT AE
UNECERec20 list.

ERPNext v16 has its own UOM.common_code, but it uses Rec 21 codes for packaging
(for example "BX" instead of "XBX"), which PINT AE rejects, so it is never read.
"""

STANDARD_UOM_CODES = {
	# Count
	"Nos": "H87",  # piece
	"Unit": "C62",  # one
	"Box": "XBX",
	"Pair": "PR",
	"Set": "SET",
	# Mass
	"Kg": "KGM",
	"Gram": "GRM",
	"Milligram": "MGM",
	"Microgram": "MC",
	"Tonne": "TNE",
	"Pound": "LBR",
	"Ounce": "ONZ",
	"Carat": "CTM",  # metric carat
	"Stone": "STI",
	# Volume
	"Litre": "LTR",
	"Millilitre": "MLT",
	"Centilitre": "CLT",
	"Decilitre": "DLT",
	"Cubic Meter": "MTQ",
	"Cubic Centimeter": "CMQ",
	"Cubic Millimeter": "MMQ",
	"Cubic Decimeter": "DMQ",
	"Cubic Foot": "FTQ",
	"Cubic Inch": "INQ",
	"Cubic Yard": "YDQ",
	"Gallon (UK)": "GLI",
	"Gallon Liquid (US)": "GLL",
	# Length
	"Meter": "MTR",
	"Centimeter": "CMT",
	"Millimeter": "MMT",
	"Decimeter": "DMT",
	"Kilometer": "KMT",
	"Micrometer": "4H",
	"Inch": "INH",
	"Foot": "FOT",
	"Yard": "YRD",
	"Mile": "SMI",
	"Mile (Nautical)": "NMI",
	# Area
	"Square Meter": "MTK",
	"Square Centimeter": "CMK",
	"Square Kilometer": "KMK",
	"Square Foot": "FTK",
	"Square Inch": "INK",
	"Square Yard": "YDK",
	"Square Mile": "MIK",
	"Hectare": "H18",  # square hectometre; the older HAR code is no longer in Rec 20
	"Acre": "ACR",
	# Time
	"Second": "SEC",
	"Minute": "MIN",
	"Hour": "HUR",
	"Day": "DAY",
	"Week": "WEE",
	# Energy and power
	"Watt": "WTT",
	"Kilowatt": "KWT",
	"Megawatt": "MAW",
	"Watt-Hour": "WHR",
	"Kilowatt-Hour": "KWH",
	"Joule": "JOU",
	"Kilojoule": "KJO",
	# Other
	"Percent": "P1",
}
