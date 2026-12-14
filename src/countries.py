"""Country lookup and a conservative heuristic that derives an ISO country code from a location string.

Most ATS return an explicit country (Lever, SmartRecruiters, Recruitee, Workable, Teamtailor,
EasyCruit, Ashby). Parsing free text is only a fallback (mainly Greenhouse and Personio), so the
heuristic prefers returning ``None`` over guessing.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

# "CODE|English name|alias|alias..." - ISO 3166-1 alpha-2 with common English, native and
# Scandinavian/German names. Region words (Europe, EMEA, Remote) are deliberately absent.
_COUNTRY_TABLE = """
AD|Andorra
AE|United Arab Emirates|UAE|U.A.E.|Emirates
AF|Afghanistan
AG|Antigua and Barbuda
AI|Anguilla
AL|Albania|Shqiperia
AM|Armenia
AO|Angola
AR|Argentina
AS|American Samoa
AT|Austria|Osterreich|Oesterreich|Østerrike
AU|Australia
AW|Aruba
AX|Aland Islands|Åland
AZ|Azerbaijan
BA|Bosnia and Herzegovina|Bosnia & Herzegovina|Bosnia
BB|Barbados
BD|Bangladesh
BE|Belgium|Belgique|Belgie|België|Belgien
BF|Burkina Faso
BG|Bulgaria
BH|Bahrain
BI|Burundi
BJ|Benin
BM|Bermuda
BN|Brunei|Brunei Darussalam
BO|Bolivia
BR|Brazil|Brasil|Brasilien
BS|Bahamas|The Bahamas
BT|Bhutan
BW|Botswana
BY|Belarus
BZ|Belize
CA|Canada|Kanada
CD|Democratic Republic of the Congo|DR Congo|DRC|Congo-Kinshasa
CF|Central African Republic
CG|Republic of the Congo|Congo|Congo-Brazzaville
CH|Switzerland|Schweiz|Suisse|Svizzera|Sveits
CI|Cote d'Ivoire|Côte d'Ivoire|Ivory Coast
CL|Chile
CM|Cameroon
CN|China|PRC|People's Republic of China|Kina
CO|Colombia
CR|Costa Rica
CU|Cuba
CV|Cape Verde|Cabo Verde
CW|Curacao|Curaçao
CY|Cyprus
CZ|Czechia|Czech Republic|Cesko|Česko|Ceska republika|Tschechien|Tsjekkia
DE|Germany|Deutschland|Tyskland|Allemagne
DJ|Djibouti
DK|Denmark|Danmark|Dänemark|Daenemark
DM|Dominica
DO|Dominican Republic
DZ|Algeria
EC|Ecuador
EE|Estonia|Eesti|Estland
EG|Egypt
ER|Eritrea
ES|Spain|España|Espana|Spanien|Spania
ET|Ethiopia
FI|Finland|Suomi|Finnland
FJ|Fiji
FO|Faroe Islands|Faroes|Færøyene|Færøerne|Føroyar
FR|France|Frankrike|Frankreich
GA|Gabon
GB|United Kingdom|UK|U.K.|Great Britain|Britain|England|Scotland|Wales|Northern Ireland|Storbritannia|Storbritannien|Vereinigtes Königreich|GBR
GD|Grenada
GE|Georgia (country)|Sakartvelo
GH|Ghana
GI|Gibraltar
GL|Greenland|Grønland|Kalaallit Nunaat
GM|Gambia|The Gambia
GN|Guinea
GQ|Equatorial Guinea
GR|Greece|Hellas|Griechenland
GT|Guatemala
GU|Guam
GY|Guyana
HK|Hong Kong|Hong Kong SAR
HN|Honduras
HR|Croatia|Hrvatska|Kroatien|Kroatia
HT|Haiti
HU|Hungary|Magyarorszag|Magyarország|Ungarn
ID|Indonesia
IE|Ireland|Eire|Éire|Irland|Republic of Ireland
IL|Israel
IM|Isle of Man
IN|India|Indien
IQ|Iraq
IR|Iran
IS|Iceland|Ísland|Island
IT|Italy|Italia|Italien
JE|Jersey
JM|Jamaica
JO|Jordan
JP|Japan
KE|Kenya
KG|Kyrgyzstan
KH|Cambodia
KR|South Korea|Korea|Republic of Korea|Sør-Korea|Südkorea
KW|Kuwait
KY|Cayman Islands
KZ|Kazakhstan
LA|Laos
LB|Lebanon
LI|Liechtenstein
LK|Sri Lanka
LR|Liberia
LT|Lithuania|Lietuva|Litauen
LU|Luxembourg|Luxemburg
LV|Latvia|Latvija|Lettland
LY|Libya
MA|Morocco|Maroc|Marokko
MC|Monaco
MD|Moldova
ME|Montenegro
MG|Madagascar
MK|North Macedonia|Macedonia
ML|Mali
MM|Myanmar|Burma
MN|Mongolia
MO|Macao|Macau
MT|Malta
MU|Mauritius
MV|Maldives
MW|Malawi
MX|Mexico|México|Mexiko
MY|Malaysia
MZ|Mozambique
NA|Namibia
NG|Nigeria
NI|Nicaragua
NL|Netherlands|The Netherlands|Nederland|Holland|Niederlande|Nederländerna
NO|Norway|Norge|Noreg|Norwegen
NP|Nepal
NZ|New Zealand|Aotearoa
OM|Oman
PA|Panama
PE|Peru
PG|Papua New Guinea
PH|Philippines|The Philippines
PK|Pakistan
PL|Poland|Polska|Polen
PR|Puerto Rico
PS|Palestine
PT|Portugal
PY|Paraguay
QA|Qatar
RE|Reunion|Réunion
RO|Romania|România|Rumänien
RS|Serbia|Srbija
RU|Russia|Russian Federation
RW|Rwanda
SA|Saudi Arabia|KSA
SC|Seychelles
SD|Sudan
SE|Sweden|Sverige|Schweden
SG|Singapore
SI|Slovenia|Slovenija
SK|Slovakia|Slovensko
SL|Sierra Leone
SM|San Marino
SN|Senegal
SO|Somalia
SR|Suriname
SV|El Salvador
SY|Syria
SZ|Eswatini|Swaziland
TG|Togo
TH|Thailand
TJ|Tajikistan
TM|Turkmenistan
TN|Tunisia
TR|Turkey|Türkiye|Turkiye
TT|Trinidad and Tobago
TW|Taiwan
TZ|Tanzania
UA|Ukraine
UG|Uganda
US|United States|United States of America|USA|U.S.|U.S.A.|US|America|Amerika
UY|Uruguay
UZ|Uzbekistan
VE|Venezuela
VN|Vietnam|Viet Nam
XK|Kosovo
YE|Yemen
ZA|South Africa
ZM|Zambia
ZW|Zimbabwe
"""

_US_STATES = """
AL|Alabama
AK|Alaska
AZ|Arizona
AR|Arkansas
CA|California
CO|Colorado
CT|Connecticut
DE|Delaware
FL|Florida
GA|Georgia
HI|Hawaii
ID|Idaho
IL|Illinois
IN|Indiana
IA|Iowa
KS|Kansas
KY|Kentucky
LA|Louisiana
ME|Maine
MD|Maryland
MA|Massachusetts
MI|Michigan
MN|Minnesota
MS|Mississippi
MO|Missouri
MT|Montana
NE|Nebraska
NV|Nevada
NH|New Hampshire
NJ|New Jersey
NM|New Mexico
NY|New York
NC|North Carolina
ND|North Dakota
OH|Ohio
OK|Oklahoma
OR|Oregon
PA|Pennsylvania
RI|Rhode Island
SC|South Carolina
SD|South Dakota
TN|Tennessee
TX|Texas
UT|Utah
VT|Vermont
VA|Virginia
WA|Washington
WV|West Virginia
WI|Wisconsin
WY|Wyoming
DC|District of Columbia|Washington DC|Washington D.C.
"""

# Canadian provinces: full names always map to CA; only codes that do not clash with ISO codes do.
_CA_PROVINCES = (
    "Ontario|Quebec|Québec|British Columbia|Alberta|Manitoba|Saskatchewan|Nova Scotia|"
    "New Brunswick|Newfoundland and Labrador|Prince Edward Island|Yukon|Northwest Territories|Nunavut"
)
_CA_PROVINCE_CODES = {"ON", "QC", "BC", "AB", "MB", "NB", "NS", "PE"}

# Unambiguous large cities and tech hubs (accent-insensitive). Used before state/ISO-code guessing.
_CITY_TABLE = """
NO|Oslo|Bergen|Trondheim|Stavanger|Kristiansand|Tromsø|Tromso|Drammen|Fredrikstad|Sandnes|Bodø|Bodo|Ålesund|Alesund|Lillestrøm|Lillestrom|Lysaker|Fornebu|Sandvika|Asker|Bærum|Baerum|Hamar|Gjøvik|Sarpsborg|Haugesund|Molde|Kongsberg|Horten|Porsgrunn|Skien|Larvik|Tønsberg|Tonsberg|Arendal|Jessheim|Gardermoen|Lillehammer|Harstad|Narvik|Mo i Rana|Steinkjer
SE|Stockholm|Gothenburg|Göteborg|Goteborg|Malmö|Malmo|Uppsala|Lund|Linköping|Linkoping|Västerås|Vasteras|Örebro|Orebro|Helsingborg|Norrköping|Norrkoping|Jönköping|Jonkoping|Umeå|Umea|Luleå|Lulea|Sundsvall|Karlstad|Gävle|Gavle|Växjö|Vaxjo|Solna|Kista|Sundbyberg|Södertälje|Sodertalje|Halmstad|Borås|Boras|Eskilstuna|Kalmar|Karlskrona|Skövde|Skovde|Trollhättan|Trollhattan
DK|Copenhagen|København|Kobenhavn|Aarhus|Århus|Odense|Aalborg|Ålborg|Esbjerg|Kolding|Vejle|Horsens|Randers|Roskilde|Lyngby|Kongens Lyngby|Herlev|Ballerup|Billund|Hellerup|Søborg|Soborg|Glostrup|Taastrup|Bagsværd|Bagsvaerd|Hillerød|Hillerod|Silkeborg|Herning|Viborg|Fredericia|Sønderborg|Sonderborg|Næstved|Naestved
FI|Helsinki|Helsingfors|Espoo|Tampere|Turku|Åbo|Oulu|Vantaa|Jyväskylä|Jyvaskyla|Lahti|Kuopio|Vaasa|Joensuu|Lappeenranta
IS|Reykjavik|Reykjavík
DE|Berlin|Munich|München|Muenchen|Hamburg|Frankfurt|Frankfurt am Main|Cologne|Köln|Koeln|Düsseldorf|Dusseldorf|Duesseldorf|Stuttgart|Leipzig|Dresden|Hannover|Hanover|Nuremberg|Nürnberg|Nuernberg|Bremen|Essen|Dortmund|Bonn|Karlsruhe|Mannheim|Heidelberg|Potsdam|Aachen|Freiburg|Wiesbaden|Mainz|Münster|Muenster|Augsburg|Regensburg|Ingolstadt|Wolfsburg|Braunschweig|Kiel|Rostock|Erlangen|Darmstadt|Ulm
GB|London|Manchester|Edinburgh|Glasgow|Birmingham|Bristol|Leeds|Liverpool|Oxford|Belfast|Cardiff|Nottingham|Sheffield|Brighton|Milton Keynes|Aberdeen|Southampton|Leicester|Coventry|Newcastle upon Tyne|Reading
IE|Dublin|Cork|Galway|Limerick
NL|Amsterdam|Rotterdam|The Hague|Den Haag|Utrecht|Eindhoven|Groningen|Leiden|Delft|Haarlem|Nijmegen|Tilburg|Breda|Arnhem|Hilversum|Amstelveen|Schiphol|Hoofddorp|Enschede|Zwolle|Maastricht
BE|Brussels|Bruxelles|Brussel|Antwerp|Antwerpen|Ghent|Gent|Leuven|Liège|Liege|Mechelen|Bruges|Brugge
LU|Luxembourg City
FR|Paris|Lyon|Marseille|Toulouse|Lille|Nantes|Bordeaux|Nice|Sophia Antipolis|Grenoble|Rennes|Strasbourg|Montpellier
ES|Madrid|Barcelona|Valencia|Seville|Sevilla|Malaga|Málaga|Bilbao|Zaragoza|Palma|Palma de Mallorca|Alicante
PT|Lisbon|Lisboa|Porto|Braga|Coimbra
IT|Milan|Milano|Rome|Roma|Turin|Torino|Bologna|Florence|Firenze|Naples|Napoli|Genoa|Genova|Padua|Padova
CH|Zurich|Zürich|Geneva|Genève|Geneve|Genf|Basel|Lausanne|Bern|Zug|Lugano|Winterthur
AT|Vienna|Wien|Graz|Linz|Salzburg|Innsbruck
PL|Warsaw|Warszawa|Krakow|Kraków|Cracow|Wroclaw|Wrocław|Gdansk|Gdańsk|Poznan|Poznań|Lodz|Łódź|Katowice|Szczecin|Lublin|Gdynia
CZ|Prague|Praha|Brno|Ostrava
SK|Bratislava|Kosice|Košice
HU|Budapest|Debrecen
RO|Bucharest|București|Bucuresti|Cluj-Napoca|Cluj|Iasi|Iași|Timisoara|Timișoara|Brasov|Brașov
BG|Sofia|Plovdiv|Varna
GR|Athens|Athina|Thessaloniki
GE|Tbilisi|Batumi
TR|Istanbul|İstanbul|Ankara|Izmir|İzmir
UA|Kyiv|Kiev|Lviv|Kharkiv|Odesa|Odessa|Dnipro
EE|Tallinn|Tartu
LV|Riga|Rīga
LT|Vilnius|Kaunas
RS|Belgrade|Beograd|Novi Sad
HR|Zagreb
SI|Ljubljana
CY|Limassol|Nicosia|Larnaca
MT|Valletta|Sliema|St. Julian's
IL|Tel Aviv|Tel Aviv-Yafo|Jerusalem|Haifa|Herzliya|Ra'anana|Petah Tikva
AE|Dubai|Abu Dhabi|Sharjah
SA|Riyadh|Jeddah|Dammam
QA|Doha
EG|Cairo
IN|Bangalore|Bengaluru|Mumbai|Delhi|New Delhi|Gurgaon|Gurugram|Noida|Hyderabad|Chennai|Pune|Kolkata|Ahmedabad|Kochi|Jaipur|Coimbatore|Chandigarh|Thiruvananthapuram|Indore
SG|Singapore
JP|Tokyo|Osaka|Kyoto|Yokohama|Fukuoka
KR|Seoul|Busan|Pangyo
CN|Beijing|Shanghai|Shenzhen|Guangzhou|Hangzhou|Chengdu|Suzhou|Nanjing|Wuhan
HK|Hong Kong
TW|Taipei|Hsinchu
AU|Sydney|Melbourne|Brisbane|Perth|Adelaide|Canberra|Gold Coast
NZ|Auckland|Wellington|Christchurch
CA|Toronto|Vancouver|Montreal|Montréal|Ottawa|Calgary|Edmonton|Waterloo|Quebec City|Winnipeg|Halifax|Kitchener|Mississauga
US|New York City|NYC|San Francisco|San Francisco Bay Area|Bay Area|Los Angeles|Seattle|Boston|Austin|Chicago|Denver|Atlanta|Miami|San Jose|Palo Alto|Mountain View|Menlo Park|Sunnyvale|Cupertino|Redwood City|San Mateo|Santa Clara|San Diego|Philadelphia|Pittsburgh|Detroit|Minneapolis|Salt Lake City|Phoenix|Dallas|Houston|Nashville|Raleigh|Columbus|Brooklyn|Oakland|Irvine|Santa Monica|Boulder|Somerville|Baltimore|St. Louis|Kansas City|Indianapolis|Cincinnati|Cleveland|Tampa|Orlando|Las Vegas|Sacramento|Durham|Ann Arbor|Madison|Milwaukee|Richmond|Arlington|Reston|McLean|Bellevue|Redmond|Kirkland|Plano|Scottsdale|Tempe|Hoboken|Jersey City|Stamford|New Haven|Princeton
MX|Mexico City|Ciudad de México|Ciudad de Mexico|CDMX|Guadalajara|Monterrey|Querétaro|Queretaro|Tijuana
BR|São Paulo|Sao Paulo|Rio de Janeiro|Curitiba|Belo Horizonte|Porto Alegre|Florianópolis|Florianopolis|Campinas|Recife|Brasília|Brasilia
AR|Buenos Aires|Córdoba|Cordoba|Rosario|Mendoza
CL|Santiago de Chile
CO|Bogotá|Bogota|Medellín|Medellin|Cali|Barranquilla
PE|Lima
UY|Montevideo
EC|Quito|Guayaquil
NG|Lagos|Abuja
KE|Nairobi
ZA|Cape Town|Johannesburg|Durban|Pretoria
GH|Accra
RW|Kigali
MA|Casablanca|Rabat
PH|Manila|Makati|Taguig|Cebu|Quezon City
ID|Jakarta|Bandung|Surabaya
MY|Kuala Lumpur|Penang|Cyberjaya
TH|Bangkok|Chiang Mai
VN|Ho Chi Minh City|Hanoi|Da Nang
PK|Karachi|Lahore|Islamabad
BD|Dhaka
LK|Colombo
"""

# Separators inside location strings: commas, slashes, brackets, bullets ("SF • NYC") and spaced dashes.
_LOCATION_SPLIT = re.compile(r"[,;/|()\[\]\N{BULLET}\N{MIDDLE DOT}]+|\s[-\N{EN DASH}\N{EM DASH}]\s")

# 2-letter tokens that are too ambiguous to read as ISO codes on their own.
_AMBIGUOUS_CODES = {"NA", "SA", "EU", "UN", "AM", "PM", "TO"}


def fold(text: str) -> str:
    """Case- and accent-insensitive form used for all lookups (keeps æøå-style letters)."""
    normalized = unicodedata.normalize("NFKD", text)
    stripped = "".join(ch for ch in normalized if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", stripped).strip().casefold()


def _parse_table(table: str) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for line in table.strip().splitlines():
        code, *names = [part.strip() for part in line.split("|")]
        for name in names:
            mapping.setdefault(fold(name), code)
    return mapping


_COUNTRY_NAMES: dict[str, str] = {}  # code -> English name
for _line in _COUNTRY_TABLE.strip().splitlines():
    _code, _english = _line.split("|")[:2]
    _COUNTRY_NAMES[_code] = _english

_ALIAS_TO_CODE = _parse_table(_COUNTRY_TABLE)
_ISO_CODES = set(_COUNTRY_NAMES)
_US_STATE_BY_CODE: dict[str, str] = {}
_US_STATE_NAMES: set[str] = set()
for _line in _US_STATES.strip().splitlines():
    _code, *_names = _line.split("|")
    _US_STATE_BY_CODE[_code] = _names[0]
    _US_STATE_NAMES.update(fold(n) for n in _names)
_CA_PROVINCE_NAMES = {fold(n) for n in _CA_PROVINCES.split("|")}
_CITY_TO_CODE = _parse_table(_CITY_TABLE)

_NON_PLACE_WORDS = {
    "remote", "remote first", "fully remote", "hybrid", "onsite", "on-site", "on site", "anywhere",
    "worldwide", "global", "europe", "emea", "apac", "latam", "americas", "north america", "nordics",
    "scandinavia", "european union", "eu", "dach", "benelux", "multiple locations", "various",
    "home office", "work from home", "headquarters", "hq", "office",
}


def country_name(code: str | None) -> str | None:
    return _COUNTRY_NAMES.get(code.upper()) if code else None


def country_code_from_name(value: str | None) -> str | None:
    """Map a country name, alias or ISO alpha-2 code (any case) to an ISO alpha-2 code."""
    if not value or not isinstance(value, str):
        return None
    folded = fold(value)
    if not folded:
        return None
    if folded in _ALIAS_TO_CODE:
        return _ALIAS_TO_CODE[folded]
    upper = value.strip().upper()
    if len(upper) == 2 and upper in _ISO_CODES:
        return upper
    return None


@lru_cache(maxsize=8192)
def guess_country(location: str | None) -> str | None:
    """Best-effort ISO alpha-2 country for a free-text location such as 'Austin, TX' or 'Oslo, Norway'.

    Returns None when the text is a region (Remote, EMEA) or nothing matches confidently.
    """
    if not location or not isinstance(location, str):
        return None
    raw_parts = [p.strip() for p in _LOCATION_SPLIT.split(location) if p and p.strip()]
    if not raw_parts:
        return None
    folded_parts = [fold(p) for p in raw_parts]
    city_code = next((_CITY_TO_CODE[p] for p in folded_parts if p in _CITY_TO_CODE), None)

    # 1) "City, XX" with a two-letter uppercase token: "Austin, TX", "Oslo, NO", "Toronto, ON".
    #    A US-state code wins unless the known city says otherwise ("Berlin, DE" stays Germany).
    if len(raw_parts) >= 2:
        token = raw_parts[-1]
        if len(token) == 2 and token.isupper():
            if token in _CA_PROVINCE_CODES:
                return "CA"
            if token in _US_STATE_BY_CODE:
                return token if city_code == token else "US"
            if token == "UK":
                return "GB"
            if token in _ISO_CODES and token not in _AMBIGUOUS_CODES:
                return token
    # 2) US states / Canadian provinces by name ("Paris, Texas", "London, Ontario").
    for part in reversed(folded_parts):
        if part in _US_STATE_NAMES:
            # "Georgia" is also a country: trust a Georgian city ("Tbilisi, Georgia").
            if part == "georgia" and city_code == "GE":
                return "GE"
            return "US"
        if part in _CA_PROVINCE_NAMES:
            return "CA"
    # 3) A known city anywhere in the string.
    if city_code:
        return city_code
    # 4) A full country name or alias, preferring the last part ("Remote - Germany").
    for part in reversed(folded_parts):
        if part in _NON_PLACE_WORDS:
            continue
        if part in _ALIAS_TO_CODE and len(part) > 2:
            return _ALIAS_TO_CODE[part]
    # 5) Bare codes such as "US" or "UK".
    token = location.strip()
    if len(token) == 2 and token.isupper():
        if token == "UK":
            return "GB"
        if token in _ISO_CODES and token not in _AMBIGUOUS_CODES:
            return token
    return None


def resolve_location_term(term: str) -> str | None:
    """Interpret a user's location filter term as a country (e.g. 'Norge', 'Norway', 'NO', 'UK')."""
    folded = fold(term)
    if folded in _ALIAS_TO_CODE:
        return _ALIAS_TO_CODE[folded]
    stripped = term.strip()
    if len(stripped) == 2 and stripped.upper() in _ISO_CODES:
        return stripped.upper()
    return None


def country_aliases(code: str) -> list[str]:
    """All folded names for a code (used to match location filters against country names)."""
    return [alias for alias, value in _ALIAS_TO_CODE.items() if value == code]
