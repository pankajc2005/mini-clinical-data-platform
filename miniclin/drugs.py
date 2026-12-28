"""Turn a prescription description into generic ingredient names."""
import re

BRANDS = {
    "camila": "norethindrone", "errin": "norethindrone", "jolivette": "norethindrone",
    "estrostep": "ethinyl estradiol + norethindrone",
    "kyleena": "levonorgestrel", "liletta": "levonorgestrel", "mirena": "levonorgestrel",
    "levora": "ethinyl estradiol + levonorgestrel",
    "seasonique": "ethinyl estradiol + levonorgestrel",
    "natazia": "dienogest + estradiol valerate",
    "norinyl": "mestranol + norethindrone",
    "nuvaring": "ethinyl estradiol + etonogestrel",
    "ortho": "ethinyl estradiol + norgestimate",
    "trinessa": "ethinyl estradiol + norgestimate",
    "pulmozyme": "dornase alfa", "verzenio": "abemaciclib",
    "yaz": "drospirenone + ethinyl estradiol",
}
# Salt and form words that do not change the ingredient.
ENDINGS = {"hydrochloride", "hydrocholoride", "hydrobromide", "bitartrate", "bromide",
           "sodium", "potassium", "maleate", "propionate", "acetate", "succinate",
           "sulfate", "monohydrate", "macrocrystals", "modified", "porcine"}
KEEP_WHOLE = {"ferrous sulfate"}
PREFIX = re.compile(r"^(?:abuse-deterrent\s+)?(?:nda\d+\s+)?"
                    r"(?:\d+(?:\.\d+)?\s*(?:hr|ml|actuat)\s+)*")
STRENGTH = re.compile(r"\s\d[\d.,]*\s*(?:mg|mcg|ug|g|ml|unt|meq|actuat)\b.*$")
FORM = re.compile(r"\s(?:transdermal|oral|injection|injectable|tablet|capsule)\b.*$")


def generic_name(description):
    if not description or not description.strip():
        return None
    text = PREFIX.sub("", " ".join(description.lower().split()))
    if not text:
        return None
    if text.split()[0] in BRANDS:
        return BRANDS[text.split()[0]]
    ingredients = set()
    for chunk in text.split(" / "):
        chunk = re.sub(r"\[.*?\]", "", chunk)
        chunk = FORM.sub("", STRENGTH.sub("", chunk))
        for name in chunk.split("/"):
            name = name.strip(" ,")
            if "insulin" in name and "lispro" not in name:
                name = "insulin human"
            words = name.split()
            while len(words) > 1 and words[-1] in ENDINGS and " ".join(words) not in KEEP_WHOLE:
                words.pop()
            if words:
                ingredients.add(" ".join(words))
    return " + ".join(sorted(ingredients)) or None