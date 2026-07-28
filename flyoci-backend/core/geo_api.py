"""Public geo helpers — countries and country-wise states/regions for smart questions."""

from __future__ import annotations

from rest_framework.permissions import AllowAny
from rest_framework.views import APIView

from core.views import api_error, api_success

# Canonical country → state/region lists used by Country → State smart questions.
STATES_BY_COUNTRY: dict[str, list[str]] = {
    "United Kingdom": ["England", "Scotland", "Wales", "Northern Ireland"],
    "United States": [
        "Alabama",
        "Alaska",
        "Arizona",
        "Arkansas",
        "California",
        "Colorado",
        "Connecticut",
        "Delaware",
        "Florida",
        "Georgia",
        "Hawaii",
        "Idaho",
        "Illinois",
        "Indiana",
        "Iowa",
        "Kansas",
        "Kentucky",
        "Louisiana",
        "Maine",
        "Maryland",
        "Massachusetts",
        "Michigan",
        "Minnesota",
        "Mississippi",
        "Missouri",
        "Montana",
        "Nebraska",
        "Nevada",
        "New Hampshire",
        "New Jersey",
        "New Mexico",
        "New York",
        "North Carolina",
        "North Dakota",
        "Ohio",
        "Oklahoma",
        "Oregon",
        "Pennsylvania",
        "Rhode Island",
        "South Carolina",
        "South Dakota",
        "Tennessee",
        "Texas",
        "Utah",
        "Vermont",
        "Virginia",
        "Washington",
        "Washington DC",
        "West Virginia",
        "Wisconsin",
        "Wyoming",
    ],
    "Canada": [
        "Alberta",
        "British Columbia",
        "Manitoba",
        "New Brunswick",
        "Newfoundland and Labrador",
        "Northwest Territories",
        "Nova Scotia",
        "Nunavut",
        "Ontario",
        "Prince Edward Island",
        "Quebec",
        "Saskatchewan",
        "Yukon",
    ],
    "Australia": [
        "Australian Capital Territory",
        "New South Wales",
        "Northern Territory",
        "Queensland",
        "South Australia",
        "Tasmania",
        "Victoria",
        "Western Australia",
    ],
    "India": [
        "Andhra Pradesh",
        "Arunachal Pradesh",
        "Assam",
        "Bihar",
        "Chhattisgarh",
        "Delhi",
        "Goa",
        "Gujarat",
        "Haryana",
        "Himachal Pradesh",
        "Jharkhand",
        "Karnataka",
        "Kerala",
        "Madhya Pradesh",
        "Maharashtra",
        "Manipur",
        "Meghalaya",
        "Mizoram",
        "Nagaland",
        "Odisha",
        "Punjab",
        "Rajasthan",
        "Sikkim",
        "Tamil Nadu",
        "Telangana",
        "Tripura",
        "Uttar Pradesh",
        "Uttarakhand",
        "West Bengal",
        "Andaman and Nicobar Islands",
        "Chandigarh",
        "Dadra and Nagar Haveli and Daman and Diu",
        "Jammu and Kashmir",
        "Ladakh",
        "Lakshadweep",
        "Puducherry",
        "Other",
    ],
    "United Arab Emirates": [
        "Abu Dhabi",
        "Dubai",
        "Sharjah",
        "Ajman",
        "Fujairah",
        "Ras Al Khaimah",
        "Umm Al Quwain",
    ],
    "Germany": [
        "Baden-Württemberg",
        "Bavaria",
        "Berlin",
        "Brandenburg",
        "Bremen",
        "Hamburg",
        "Hesse",
        "Lower Saxony",
        "Mecklenburg-Vorpommern",
        "North Rhine-Westphalia",
        "Rhineland-Palatinate",
        "Saarland",
        "Saxony",
        "Saxony-Anhalt",
        "Schleswig-Holstein",
        "Thuringia",
    ],
    "Singapore": ["Singapore"],
    "New Zealand": [
        "Auckland",
        "Bay of Plenty",
        "Canterbury",
        "Gisborne",
        "Hawke's Bay",
        "Manawatū-Whanganui",
        "Marlborough",
        "Nelson",
        "Northland",
        "Otago",
        "Southland",
        "Taranaki",
        "Tasman",
        "Waikato",
        "Wellington",
        "West Coast",
    ],
    "Ireland": [
        "Carlow",
        "Cavan",
        "Clare",
        "Cork",
        "Donegal",
        "Dublin",
        "Galway",
        "Kerry",
        "Kildare",
        "Kilkenny",
        "Laois",
        "Leitrim",
        "Limerick",
        "Longford",
        "Louth",
        "Mayo",
        "Meath",
        "Monaghan",
        "Offaly",
        "Roscommon",
        "Sligo",
        "Tipperary",
        "Waterford",
        "Westmeath",
        "Wexford",
        "Wicklow",
    ],
    "Netherlands": [
        "Drenthe",
        "Flevoland",
        "Friesland",
        "Gelderland",
        "Groningen",
        "Limburg",
        "North Brabant",
        "North Holland",
        "Overijssel",
        "South Holland",
        "Utrecht",
        "Zeeland",
    ],
    "Malaysia": [
        "Johor",
        "Kedah",
        "Kelantan",
        "Kuala Lumpur",
        "Labuan",
        "Malacca",
        "Negeri Sembilan",
        "Pahang",
        "Penang",
        "Perak",
        "Perlis",
        "Putrajaya",
        "Sabah",
        "Sarawak",
        "Selangor",
        "Terengganu",
    ],
    "Mauritius": ["Port Louis", "Curepipe", "Quatre Bornes", "Vacoas-Phoenix", "Other"],
}

_ALIASES: dict[str, str] = {
    "uk": "United Kingdom",
    "great britain": "United Kingdom",
    "britain": "United Kingdom",
    "england": "United Kingdom",
    "usa": "United States",
    "us": "United States",
    "u.s.": "United States",
    "u.s.a.": "United States",
    "america": "United States",
    "uae": "United Arab Emirates",
    "dubai": "United Arab Emirates",
}


def _normalize(value: str) -> str:
    return (value or "").strip().lower().replace("  ", " ")


def resolve_country_name(country: str) -> str | None:
    raw = (country or "").strip()
    if not raw:
        return None
    key = _normalize(raw)
    if key in _ALIASES:
        return _ALIASES[key]
    for name in STATES_BY_COUNTRY:
        if _normalize(name) == key:
            return name
    return None


def states_for_country(country: str) -> list[str]:
    resolved = resolve_country_name(country)
    if not resolved:
        return []
    return list(STATES_BY_COUNTRY.get(resolved) or [])


class PublicGeoCountriesAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request):
        countries = sorted(STATES_BY_COUNTRY.keys())
        return api_success("Countries", {"countries": countries})


class PublicGeoCountryStatesAPIView(APIView):
    permission_classes = [AllowAny]

    def get(self, request, country: str):
        resolved = resolve_country_name(country)
        if not resolved:
            # Also accept URL-encoded names / query ?country=
            query_country = str(request.query_params.get("country") or "").strip()
            resolved = resolve_country_name(query_country or country)
        if not resolved:
            return api_error(
                "Unknown country. Use a supported country name.",
                error_code="NOT_FOUND",
                http_status=404,
            )
        return api_success(
            "Country states",
            {
                "country": resolved,
                "states": states_for_country(resolved),
            },
        )
