import os
import re
import tempfile
import pytesseract
from datetime import date
from PIL import Image

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods
from passporteye import read_mrz

import platform
if platform.system() == "Windows":
    pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"
else:
    pytesseract.pytesseract.tesseract_cmd = "/usr/bin/tesseract"
    
NATIONALITY_MAP = {
    "AFG": "Afghan", "AGO": "Angolan", "ALB": "Albanian", "AND": "Andorran",
    "ARE": "Emirati", "ARG": "Argentine", "ARM": "Armenian", "AUS": "Australian",
    "AUT": "Austrian", "AZE": "Azerbaijani", "BDI": "Burundian", "BEL": "Belgian",
    "BEN": "Beninese", "BFA": "Burkinabe", "BGD": "Bangladeshi", "BGR": "Bulgarian",
    "BHR": "Bahraini", "BHS": "Bahamian", "BIH": "Bosnian", "BLR": "Belarusian",
    "BLZ": "Belizean", "BOL": "Bolivian", "BRA": "Brazilian", "BRB": "Barbadian",
    "BRN": "Bruneian", "BTN": "Bhutanese", "BWA": "Botswanan", "CAF": "Central African",
    "CAN": "Canadian", "CHE": "Swiss", "CHL": "Chilean", "CHN": "Chinese",
    "CIV": "Ivorian", "CMR": "Cameroonian", "COD": "Congolese (DRC)", "COG": "Congolese",
    "COL": "Colombian", "COM": "Comorian", "CPV": "Cape Verdean", "CRI": "Costa Rican",
    "CUB": "Cuban", "CYP": "Cypriot", "CZE": "Czech", "DEU": "German",
    "DJI": "Djiboutian", "DMA": "Dominican", "DNK": "Danish", "DOM": "Dominican",
    "DZA": "Algerian", "ECU": "Ecuadorian", "EGY": "Egyptian", "ERI": "Eritrean",
    "ESP": "Spanish", "EST": "Estonian", "ETH": "Ethiopian", "FIN": "Finnish",
    "FJI": "Fijian", "FRA": "French", "FSM": "Micronesian", "GAB": "Gabonese",
    "GBR": "British", "GEO": "Georgian", "GHA": "Ghanaian", "GIN": "Guinean",
    "GMB": "Gambian", "GNB": "Bissau-Guinean", "GNQ": "Equatorial Guinean",
    "GRC": "Greek", "GRD": "Grenadian", "GTM": "Guatemalan", "GUY": "Guyanese",
    "HKG": "Hong Kong", "HND": "Honduran", "HRV": "Croatian", "HTI": "Haitian",
    "HUN": "Hungarian", "IDN": "Indonesian", "IND": "Indian", "IRL": "Irish",
    "IRN": "Iranian", "IRQ": "Iraqi", "ISL": "Icelandic", "ISR": "Israeli",
    "ITA": "Italian", "JAM": "Jamaican", "JOR": "Jordanian", "JPN": "Japanese",
    "KAZ": "Kazakhstani", "KEN": "Kenyan", "KGZ": "Kyrgyz", "KHM": "Cambodian",
    "KIR": "I-Kiribati", "KNA": "Kittitian", "KOR": "South Korean", "KWT": "Kuwaiti",
    "LAO": "Laotian", "LBN": "Lebanese", "LBR": "Liberian", "LBY": "Libyan",
    "LCA": "Saint Lucian", "LIE": "Liechtensteiner", "LKA": "Sri Lankan",
    "LSO": "Basotho", "LTU": "Lithuanian", "LUX": "Luxembourgish", "LVA": "Latvian",
    "MAC": "Macanese", "MAR": "Moroccan", "MCO": "Monegasque", "MDA": "Moldovan",
    "MDG": "Malagasy", "MDV": "Maldivian", "MEX": "Mexican", "MHL": "Marshallese",
    "MKD": "Macedonian", "MLI": "Malian", "MLT": "Maltese", "MMR": "Burmese",
    "MNE": "Montenegrin", "MNG": "Mongolian", "MOZ": "Mozambican", "MRT": "Mauritanian",
    "MUS": "Mauritian", "MWI": "Malawian", "MYS": "Malaysian", "NAM": "Namibian",
    "NER": "Nigerien", "NGA": "Nigerian", "NIC": "Nicaraguan", "NLD": "Dutch",
    "NOR": "Norwegian", "NPL": "Nepalese", "NRU": "Nauruan", "NZL": "New Zealander",
    "OMN": "Omani", "PAK": "Pakistani", "PAN": "Panamanian", "PER": "Peruvian",
    "PHL": "Filipino", "PLW": "Palauan", "PNG": "Papua New Guinean", "POL": "Polish",
    "PRK": "North Korean", "PRT": "Portuguese", "PRY": "Paraguayan", "PSE": "Palestinian",
    "QAT": "Qatari", "ROU": "Romanian", "RUS": "Russian", "RWA": "Rwandan",
    "SAU": "Saudi Arabian", "SDN": "Sudanese", "SEN": "Senegalese", "SGP": "Singaporean",
    "SLB": "Solomon Islander", "SLE": "Sierra Leonean", "SLV": "Salvadoran",
    "SMR": "Sammarinese", "SOM": "Somali", "SRB": "Serbian", "SSD": "South Sudanese",
    "STP": "Santomean", "SUR": "Surinamese", "SVK": "Slovak", "SVN": "Slovenian",
    "SWE": "Swedish", "SWZ": "Swazi", "SYC": "Seychellois", "SYR": "Syrian",
    "TCD": "Chadian", "TGO": "Togolese", "THA": "Thai", "TJK": "Tajik",
    "TKM": "Turkmen", "TLS": "Timorese", "TON": "Tongan", "TTO": "Trinidadian",
    "TUN": "Tunisian", "TUR": "Turkish", "TUV": "Tuvaluan", "TWN": "Taiwanese",
    "TZA": "Tanzanian", "UGA": "Ugandan", "UKR": "Ukrainian", "URY": "Uruguayan",
    "USA": "American", "UZB": "Uzbekistani", "VAT": "Vatican", "VCT": "Vincentian",
    "VEN": "Venezuelan", "VNM": "Vietnamese", "VUT": "Ni-Vanuatu", "WSM": "Samoan",
    "XKX": "Kosovan", "YEM": "Yemeni", "ZAF": "South African", "ZMB": "Zambian",
    "ZWE": "Zimbabwean", "D": "German", "COK": "Cook Islander", "NIU": "Niuean",
}


def format_mrz_date(raw):
    """Convert YYMMDD → YYYY-MM-DD, stripping any non-digit noise."""
    if not raw:
        return ""
    raw = "".join(filter(str.isdigit, raw))
    if len(raw) < 6:
        return ""
    yy = int(raw[0:2])
    mm = raw[2:4]
    dd = raw[4:6]
    yyyy = 2000 + yy if yy <= 30 else 1900 + yy
    return f"{yyyy}-{mm}-{dd}"


def get_passenger_type(dob_str):
    if not dob_str:
        return "adult"
    try:
        dob = date.fromisoformat(dob_str)
        age = (date.today() - dob).days / 365.25
        if age < 2:   return "infant"
        if age < 12:  return "child"
        if age < 18:  return "youth"
        return "adult"
    except Exception:
        return "adult"


def crop_to_mrz(image_path):
    """
    Crop the image to the bottom 28% where the MRZ zone always lives,
    save to a new temp file, and return its path.
    Falls back to original path if anything goes wrong.
    """
    try:
        img = Image.open(image_path).convert("RGB")
        w, h = img.size
        # MRZ is always in the bottom ~25-30% of a passport page
        top = int(h * 0.72)
        cropped = img.crop((0, top, w, h))
        # Scale up 2x — helps Tesseract read the monospace MRZ font
        cropped = cropped.resize((w * 2, (h - top) * 2), Image.LANCZOS)
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".png")
        cropped.save(tmp.name, "PNG")
        tmp.close()
        return tmp.name
    except Exception:
        return image_path  # fallback to full image


def parse_mrz_with_pytesseract(image_path):
    """
    Direct pytesseract fallback — reads MRZ lines and parses them manually.
    Used when passporteye fails or returns garbage.
    """
    text = pytesseract.image_to_string(
        Image.open(image_path),
        config="--psm 6 -c tessedit_char_whitelist=ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789<",
    )

    lines = []
    for line in text.split("\n"):
        clean = (
            line.strip()
            .upper()
            .replace(" ", "")
            .replace("«", "<")
            .replace("(", "<")
            .replace("[", "<")
            .replace(")", "<")
            .replace("]", "<")
        )
        clean = re.sub(r"[^A-Z0-9<]", "<", clean)
        if len(clean) >= 30:
            lines.append(clean.ljust(44, "<")[:44])

    # Find TD3 passport MRZ pair (line1 starts with P)
    mrz1, mrz2 = None, None
    for i in range(len(lines) - 1):
        if lines[i].startswith("P"):
            mrz1, mrz2 = lines[i], lines[i + 1]
            break

    if not mrz1 or not mrz2:
        return None

    # Parse line 1: P<CCCsurname<<given<<<<<...
    surname_end = mrz1.find("<<", 5)
    surname = mrz1[5:surname_end].replace("<", " ").strip() if surname_end != -1 else ""
    given_part = mrz1[surname_end + 2:].replace("<", " ").strip() if surname_end != -1 else ""
    first_name = given_part.split()[0] if given_part else ""

    print(f"MRZ1: {mrz1}")
    print(f"MRZ2: {mrz2}")
    print(f"surname_end: {surname_end}, surname: {surname}, given_part: {given_part}, first_name: {first_name}")

    # Parse line 2: passport_no(9) check(1) nat(3) dob(6) check(1) sex(1) expiry(6) ...
    # REPLACE the end of parse_mrz_with_pytesseract:

    # Parse line 2
    passport_number = mrz2[0:9].replace("<", "").strip()

    if mrz2[9].isalpha():
        nationality_raw = mrz2[9:12].replace("<", "").strip().upper()
        dob_raw = "".join(filter(str.isdigit, mrz2[12:18]))
        sex = mrz2[19] if len(mrz2) > 19 else ""
        expiry_raw = "".join(filter(str.isdigit, mrz2[20:26]))
    else:
        nationality_raw = mrz2[10:13].replace("<", "").strip().upper()
        dob_raw = "".join(filter(str.isdigit, mrz2[13:19]))
        sex = mrz2[20] if len(mrz2) > 20 else ""
        expiry_raw = "".join(filter(str.isdigit, mrz2[21:27]))

    print(f"passport='{passport_number}' nat='{nationality_raw}' dob='{dob_raw}' expiry='{expiry_raw}' sex='{sex}'")

    result = {
        "firstName": first_name,
        "lastName": surname,
        "passportNumber": passport_number,
        "nationality": NATIONALITY_MAP.get(nationality_raw, nationality_raw),
        "dob": format_mrz_date(dob_raw),
        "expiry": format_mrz_date(expiry_raw),
        "sex": sex,
    }

    print(f"RESULT: {result}")
    return result
    nationality_raw = mrz2[10:13].replace("<", "").strip().upper()
    dob_raw = "".join(filter(str.isdigit, mrz2[13:19]))
    sex = mrz2[20] if len(mrz2) > 20 else ""
    expiry_raw = "".join(filter(str.isdigit, mrz2[21:27]))
    print(f"passport='{passport_number}' nat='{nationality_raw}' dob='{dob_raw}' expiry='{expiry_raw}' sex='{sex}'")

    return {
        "firstName": first_name,
        "lastName": surname,
        "passportNumber": passport_number,
        "nationality": NATIONALITY_MAP.get(nationality_raw, nationality_raw),
        "dob": format_mrz_date(dob_raw),
        "expiry": format_mrz_date(expiry_raw),
        "sex": sex,
    }

    print(f"RESULT: {result}")
    return result

def is_valid_parse(data: dict) -> bool:
    """Check if passporteye returned sensible values (not header garbage)."""
    surname = data.get("surname", "")
    number = data.get("number", "")
    # Passport number should be alphanumeric and ≤ 9 chars, surname should be short
    if len(surname) > 30:
        return False
    if len(number) > 12:
        return False
    if any(c in surname for c in ["/"]):
        return False
    return True


@csrf_exempt
@require_http_methods(["POST"])
def extract_passport(request):
    if "file" not in request.FILES:
        return JsonResponse({"error": "No file uploaded"}, status=400)

    uploaded_file = request.FILES["file"]
    suffix = os.path.splitext(uploaded_file.name)[1] or ".jpg"

    # Save original upload to temp file
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        for chunk in uploaded_file.chunks():
            tmp.write(chunk)
        original_path = tmp.name

    cropped_path = None

    try:
        # Step 1: Crop to MRZ zone
        cropped_path = crop_to_mrz(original_path)

        # Step 2: Try passporteye on cropped image
        mrz = read_mrz(cropped_path)

        result = None

        if mrz is not None:
            data = mrz.to_dict()
            print(f"PASSPORTEYE RAW: {data}") 
            print(f"MRZ2 raw: {data.get('number', '')}")
            print(f"nationality_raw='{data.get('nationality', '')}' | dob_raw='{data.get('date_of_birth', '')}' | expiry_raw='{data.get('expiration_date', '')}'")
            if is_valid_parse(data):
                # passporteye gave good data
                raw_nat = data.get("nationality", "").replace("<", "").strip().upper()
                given = data.get("names", "").replace("<", " ").strip()
                first_name = given.split()[0] if given else ""
                dob = format_mrz_date(data.get("date_of_birth", ""))
                expiry = format_mrz_date(data.get("expiration_date", ""))
                result = {
                    "firstName": first_name,
                    "lastName": data.get("surname", "").replace("<", " ").strip(),
                    "passportNumber": data.get("number", "").replace("<", "").strip(),
                    "nationality": NATIONALITY_MAP.get(raw_nat, raw_nat),
                    "dob": dob,
                    "expiry": expiry,
                    "passengerType": get_passenger_type(dob),
                    "sex": data.get("sex", ""),
                }

        # Step 3: Fallback to direct pytesseract if passporteye failed or gave garbage
        if result is None:
            result = parse_mrz_with_pytesseract(cropped_path)

        if result is None:
            return JsonResponse({"error": "Could not read MRZ. Please fill in manually."}, status=422)

        # Add passengerType if coming from fallback
        if "passengerType" not in result:
            result["passengerType"] = get_passenger_type(result.get("dob", ""))

        return JsonResponse(result)

    except Exception as exc:
        import traceback
        traceback.print_exc()
        return JsonResponse({"error": str(exc)}, status=500)

    finally:
        for path in [original_path, cropped_path]:
            try:
                if path and os.path.exists(path):
                    os.unlink(path)
            except Exception:
                pass