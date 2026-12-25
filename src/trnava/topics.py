"""Sort invoices into topics that residents understand.

The city publishes no category, so the topic is estimated from the words of the
subject. Rules are tried in order and the first match wins. When the subject says
nothing ("služby"), a supplier that does one thing for the city decides.
"""

import re
from dataclasses import dataclass

from trnava.normalise import fold


@dataclass(frozen=True)
class Topic:
    id: str
    short: str  # one word for a small piece of the chart
    label: str
    text: str
    words: str = ""  # pattern matched at the start of a word in the folded subject
    icos: frozenset[str] = frozenset()  # suppliers used when the subject says nothing


TOPICS = [
    Topic("odpad", "Odpad", "Odpad a čistota", "Zvoz odpadu, skládka, zberné dvory a čistenie ulíc",
          r"odpad|zvoz|vyvoz|skladk|zbern\w+ dvor|kontajner|polopodz|smetn|ko b-k|tko\b|separ|kompost|bio\b|deratiz|kafiler"
          r"|cisten\w* (mesta|komunik|ulic|verejn|chodnik|miestn|mk)",
          frozenset({"31449697"})),  # FCC Trnava
    Topic("zelen", "Zeleň", "Zeleň a ihriská", "Kosenie, stromy, výsadba, parky a detské ihriská",
          r"zelen(e)?\b|kosen|strom(y|ov|u)?\b|vysadb|ihrisk|orez|vyrub|zahradn|kvet|travn|drevin|zavlah|polievan"
          r"|(?<!technologicky )park(u|y)?\b(?!\.)"),
    Topic("cesty", "Cesty", "Cesty a doprava", "Opravy ciest a chodníkov, zimná údržba, značenie, parkovanie a cyklotrasy",
          r"zimn\w+ (udrzb|sluzb|pohotov)|komunikacie\b|komunikacii\b|mk\b|cest(a|y|e|u|n\w+|ick\w+)\b|chodnik|cyklo|doprav|parkov|park\."
          r"|vytlk|vozovk|krizovat|semafor|mhd|asfalt|autobus",
          frozenset({"53684141"})),  # Yunex, traffic control
    Topic("energie", "Energie", "Energie a voda", "Elektrina, teplo, plyn, voda a verejné osvetlenie",
          r"el\. ?en|elektrin|elektrick\w* ener|energi|plyn|tepl|vodne|stocne|zrazk|osvetlen|pitna voda|dodavka vody|vykurov"
          r"|(udrzba|prevadzka) vo\b(?! [a-z])",
          frozenset({"35743565", "31394981"})),  # MAGNA ENERGIA, ELET
    Topic("digital", "IT", "Počítače a digitálne služby", "Informačné systémy, softvér, internet a telefóny",
          r"infor\w*\.? a komunik|informacn|softv|softw|licenc|internet|telefon|telekom|mobiln|datov|pocitac|notebook|server|web"
          r"|sms|kamer|hardv|smart|digital|gis\b|sim kart|aplikaci|ikt\b|sla\b|kyber|udrzba siet|sietov|kabelaz",
          frozenset({"44102771", "35697270"})),  # TT-IT, Orange
    Topic("skoly", "Školy", "Školy a sociálna pomoc", "Škôlky, školy, jasle, pomôcky a pomoc ľuďom vrátane stavieb škôl",
          r"didakt|vytvarn|hrack|skolk|jasl|ucebn|opatrov|social|pohreb|poukazk|detsk|deti\b|matersk|zakladn\w+ skol|zsms|(ms|zs)\b(?!\.)"),
    Topic("kultura", "Kultúra", "Kultúra a šport", "Podujatia, jarmok, športoviská, inzercia a propagácia mesta",
          r"kultur(?!n\w* pamiat)|podujat|koncert|festival|jarmok|divad|vystupen|hudob|sport|propag|inzerc|umeleck|vianoc|ozvuc|galeri|knih"
          r"|tlac\b|novin|televiz|reklam|prednas"),
    Topic("stavby", "Stavby", "Stavby, pozemky a projekty", "Výstavba, rekonštrukcie, pamiatky, kúpa pozemkov a projektová dokumentácia",
          r"stav(ba|by|be|eb)|rekonstr|revitaliz|humaniz|obnov|vystavb|vybudov|projekt|pd\b|architekt|studi[ae]|geodet|geometr|zameran|statick"
          r"|dozor|vyjadren|archeolog|buracie|zateplen|pozem|parciel|parcel|pamiat"),
    Topic("budovy", "Budovy", "Správa budov a majetku", "Údržba, opravy, revízie, upratovanie a prenájom",
          r"sprav\w* majet|oprav(a|y|u|e)?\b|udrzb|servis|reviz|najom|najm|prenaj|nebyt|byt(y|ov|u)?\b|vymen|montaz|vytah|malova|nabyt"
          r"|upratov|cisten|cistiac|rohoz|zamok|kluc|strazn|ochran|bozp|poziar",
          frozenset({"36277215"})),  # STEFE Trnava
    Topic("urad", "Úrad", "Chod úradu", "Kancelárske potreby, právne služby, poplatky, poistenie, stravné a autá",
          r"kanc|toner|papier|pravn|poplat|poist|phm|pohon|predplat|audit|znalec|posudok|skolen|semin|postov|vozid|aut(o|a)\b|stravn|gastro"
          r"|oblecen|tlaciv|clensk|kolk|notar|exekuc|preklad|kurier|bank|obcerstv|repre"),
]
OTHER = Topic("ostatne", "Iné", "Nezaradené", "Z predmetu faktúry nevieme určiť, za čo mesto platilo")
ALL = [*TOPICS, OTHER]
BY_ID = {topic.id: topic for topic in ALL}

_PATTERNS = [(topic, re.compile(rf"(?<![a-z0-9])(?:{topic.words})")) for topic in TOPICS]


def classify(subject: str | None, icos: set[str]) -> Topic:
    text = fold(subject or "")
    for topic, pattern in _PATTERNS:
        if pattern.search(text):
            return topic
    return next((topic for topic in TOPICS if topic.icos & icos), OTHER)
