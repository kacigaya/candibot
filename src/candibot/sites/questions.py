"""Réponses aux questions complémentaires des recruteurs (étape après l'identité et le CV).

HelloWork affiche ces questions en listes déroulantes ou en champs texte, avec des
libellés libres. Seules les questions reconnues ici reçoivent une réponse ; une
question obligatoire inconnue laisse la candidature en `needs_review`.
"""

import re
import unicodedata
from dataclasses import dataclass

# Une question qui propose d'intégrer un cursus trahit une annonce d'école ou de CFA.
SCHOOL = "school"
# Les deux ordres existent : « intégrer notre campus » et « Quel campus souhaitez-vous intégrer ? ».
_SCHOOL = re.compile(
    r"(rejoindre|int[ée]grer|inscri|candidater? (à|a) (notre|la) formation)"
    r".{0,40}(cfa|[ée]cole|formation|campus|programme|cursus|bachelor|bts)"
    r"|(cfa|[ée]cole|formation|campus|programme|cursus|bachelor|bts)\b.{0,30}"
    r"souhait\w*[- ]vous (int[ée]grer|suivre|rejoindre)",
    re.I,
)
_CIVILITY = re.compile(r"civilit", re.I)
_AVAILABILITY = re.compile(r"disponib", re.I)
# « mobile » ou « portable » seuls parlent souvent d'autre chose : « Êtes-vous mobile ? »,
# « Avez-vous un ordinateur portable ? ».
_PHONE = re.compile(r"t[ée]l[ée]phone|num[ée]ro (de )?(portable|mobile)", re.I)
# « De combien d'années d'expérience en Restauration disposez-vous ? » (Indeed).
_EXPERIENCE = re.compile(r"ann[ée]es? d.exp[ée]rience", re.I)
_MONTHLY = re.compile(r"mensuel|par mois", re.I)
_COMMUTE = re.compile(r"\btrajet\b", re.I)
_SALARY = re.compile(r"salai|r[ée]mun[ée]ration|pr[ée]tention|attentes? (salariale|financi)", re.I)


@dataclass(frozen=True)
class Answers:
    civility: str  # texte de l'option, ex. "Madame"
    availability: str  # début du texte de l'option, ex. "immédiate"
    salaryMonthly: float  # brut mensuel visé, ex. 1867.02 (100 % du SMIC)
    salaryText: str  # réponse aux champs libres sur la rémunération
    phone: str = ""  # numéro donné quand le recruteur le demande, ex. "06 12 34 56 78"
    experience: tuple[tuple[str, int], ...] = ()  # (domaine, années), ex. (("restauration", 2),)
    commute: str = ""  # début de l'option sur le trajet domicile-travail, ex. "Oui"
    # (partie de la question, réponse), ex. (("managé des équipes", "Oui"),) ; comparé sans casse ni accents.
    custom: tuple[tuple[str, str], ...] = ()


def _plain(text: str) -> str:
    """Texte sans accents ni casse, espaces réduits : « À partir » et « A partir » se valent."""
    text = unicodedata.normalize("NFKD", text)
    return _norm("".join(c for c in text if not unicodedata.combining(c)))


def _norm(text: str) -> str:
    return " ".join(text.split()).casefold()


def _range(text: str) -> tuple[float, float] | None:
    """« 20 000€ - 25 000€ » -> (20000, 25000) ; « inférieur à 15 000€ » -> (0, 15000)."""
    numbers = [float(n.replace(" ", "").replace(" ", "")) for n in re.findall(r"\d[\d  ]*", text)]
    if not numbers:
        return None
    lowered = text.casefold()
    if len(numbers) == 1:
        if re.search(r"inf[ée]rieur|moins|jusqu", lowered):
            return 0.0, numbers[0]
        if re.search(r"sup[ée]rieur|plus|au-del", lowered):
            return numbers[0], float("inf")
        return numbers[0], numbers[0]
    return min(numbers[:2]), max(numbers[:2])


def _salaryOption(options: list[tuple[str, str]], monthly: float) -> str | None:
    """Tranche qui contient le salaire visé, en annuel ou en mensuel selon l'échelle des tranches."""
    ranges = [(value, r) for value, text in options if value and (r := _range(text))]
    if not ranges:
        return None
    # Des bornes de plusieurs milliers signalent des tranches annuelles.
    annual = max(hi if hi != float("inf") else lo for _, (lo, hi) in ranges) > 5000
    target = monthly * 12 if annual else monthly
    for value, (lo, hi) in ranges:
        if lo <= target <= hi:
            return value
    return None


def answer(label: str, options: list[tuple[str, str]] | None, answers: Answers) -> str | None:
    """Valeur à saisir pour la question `label`, `SCHOOL` pour une annonce d'école, ou None si inconnue.

    `options` vaut None pour un champ texte, sinon la liste (valeur, texte) d'une liste déroulante.
    Le téléphone est donné sans espaces : HelloWork coupe la saisie à 10 caractères.
    Une réponse vide dans la config donne None : la question reste vide et l'offre
    passe en `needs_review`, plutôt que de recevoir une réponse au hasard.
    """
    if _SCHOOL.search(label):
        return SCHOOL
    wanted = next((reply for part, reply in answers.custom if _plain(part) in _plain(label)), None)
    if wanted is not None:
        if options is None:
            return wanted
        return next(
            (value for value, text in options if value and _plain(text).startswith(_plain(wanted))), None
        )
    if options is None:
        if _SALARY.search(label):
            # Indeed n'accepte qu'un nombre entier dans « prétentions salariales brutes mensuelles ».
            if answers.salaryMonthly > 0 and _MONTHLY.search(label):
                return str(round(answers.salaryMonthly))
            return answers.salaryText or None
        if _AVAILABILITY.search(label):
            return f"Disponible {answers.availability}" if answers.availability else None
        if _PHONE.search(label):
            return "".join(answers.phone.split()) or None
        if _EXPERIENCE.search(label):
            # Premier domaine cité par la question ; aucun : la question reste vide.
            text = label.casefold()
            cited = [
                (text.find(domain.casefold()), y)
                for domain, y in answers.experience
                if domain.casefold() in text
            ]
            return str(min(cited)[1]) if cited else None
        return None
    choices = [(value, _norm(text)) for value, text in options if value]
    if _CIVILITY.search(label):
        wanted = _norm(answers.civility)
        if not wanted:
            return None
        return next((value for value, text in choices if text == wanted), None)
    if _AVAILABILITY.search(label):
        wanted = _norm(answers.availability)
        if not wanted:
            return None  # sinon toute option commencerait par ""
        return next((value for value, text in choices if text.startswith(wanted)), None)
    if _SALARY.search(label):
        return _salaryOption(options, answers.salaryMonthly) if answers.salaryMonthly > 0 else None
    if _COMMUTE.search(label) and answers.commute:
        wanted = _norm(answers.commute)
        return next((value for value, text in choices if text.startswith(wanted)), None)
    return None
