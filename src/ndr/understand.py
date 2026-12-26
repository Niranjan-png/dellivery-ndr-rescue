"""Turns one customer message into an Intent using rules. Unclear messages are left for the LLM (llm.py)."""
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta


@dataclass
class Intent:
    # opt_out | abuse | human | affirm | deny | request | off_topic | unclear
    kind: str = "unclear"
    day: date | None = None
    slot: str | None = None
    prepaid: bool = False
    refuse: bool = False
    discount: bool = False
    address: dict = field(default_factory=dict)  # any of line1, landmark, pincode
    objects: bool = False  # the message starts with a no
    agrees: bool = False  # the message starts with a yes, whatever follows
    source: str = "rules"

    @property
    def has_request(self):
        return bool(self.day or self.slot or self.prepaid or self.refuse or self.address)


def norm(text):
    text = unicodedata.normalize("NFC", text).replace("\u093c", "")  # drop the Hindi nukta: फ़ and फ match
    text = text.replace("’", "'").replace("\u200d", "").replace("\u200c", "")
    return "".join(str(unicodedata.digit(c)) if c.isdigit() and not c.isascii() else c for c in text).strip()


def rx(latin="", indic=""):
    """Latin words need word boundaries. Indic words do not: \\b breaks on Hindi and Tamil vowel signs."""
    parts = ([rf"\b(?:{latin})\b"] if latin else []) + ([f"(?:{norm(indic)})"] if indic else [])
    return re.compile("|".join(parts), re.I)


# --- Language -------------------------------------------------------------------------------------
HINGLISH = rx("haan|han|nahi|nahin|nai|kal|parso|parson|aaj|subah|shaam|dopahar|hai|hain|hoon|tha|thi|karo|kar|"
              "kijiye|bhejo|bhej|chahiye|mein|mera|meri|mujhe|kya|ko|ke|ka|ki|aap|tum|wapas|paas|theek|sahi|galat|"
              "bhai|bhaiya|paisa|paise|abhi|phir|pehle|kaun|batao|toh|do|lunga|mat|band")
TANGLISH = rx("naalai|nalaikku|naalaikku|vendam|venum|vendum|illai|illa|aama|sari|kaalai|maalai|madhiyam|"
              "anuppunga|vaanga|panam|enna|enakku|innaikku|inniku")
ENGLISH = rx("the|is|please|i|my|want|not|you|deliver|tomorrow|today|can|will|it|me|send|address|this|never|have")


def detect_language(text, current):
    text = norm(text)
    if re.search(r"[\u0b80-\u0bff]", text):
        return "ta"
    if re.search(r"[\u0900-\u097f]", text):
        return "hi"
    ta, hin, en = (len(p.findall(text)) for p in (TANGLISH, HINGLISH, ENGLISH))
    if ta and ta >= hin and ta > en:
        return "ta"
    if hin > en:
        # One stray word such as "ok ji" should not switch a Hindi-script customer to Roman script.
        return "hinglish"
    if en >= 2 or (en and len(text.split()) >= 3):
        return "en"
    return current


# --- Dates and slots ------------------------------------------------------------------------------
NOT = r"(?:not|nahi|nahin|nai|mat|no)"
DAY_WORDS = [  # longest first: "day after tomorrow" contains "tomorrow"
    (2, rx(r"day after tomorrow|day after tmrw|overmorrow|parso|parson|parsu|naalai marunaal|nalai marunal|naalanniku",
           "परसों|परसो|நாளை மறுநாள்|நாளைக்கு மறுநாள்|நாளை மறுதினம்|நாளன்னைக்கு|நாளன்னிக்கு|மறுநாள்")),
    (1, rx("tomorrow|tomorow|tommorow|tommorrow|tmrw|tmr|kal|naalai|nalai|naalaikku|nalaikku", "कल|நாளைக்கு|நாளை")),
    (0, rx("today|aaj|tonight|innaikku|inniku|indru", "आज|இன்று|இன்னைக்கு|இன்னிக்கு")),
]
WEEKDAY_WORDS = [
    rx("monday|mon|somvaar|somwar|somvar", "सोमवार|திங்கள்|திங்கட்"), rx("tuesday|tue|tues|mangalvaar|mangalwar|mangalvar", "मंगलवार|செவ்வாய்"),
    rx("wednesday|wed|budhvaar|budhwar|budhvar", "बुधवार|புதன்"), rx("thursday|thu|thurs|guruvaar|guruwar|guruvar", "गुरुवार|வியாழன்|வியாழக்"),
    rx("friday|fri|shukravaar|shukrawar|shukravar", "शुक्रवार|வெள்ளி"), rx("saturday|shanivaar|shaniwar|shanivar", "शनिवार|சனி"),
    rx("sunday|ravivaar|raviwar|ravivar|itwaar|itvaar", "रविवार|इतवार|ஞாயிறு|ஞாயிற்று"),
]
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
SLOT_WORDS = [
    ("morning", rx("morning|mrng|subah|subha|savere|kaalai|kalai", "सुबह|सवेरे|காலை")),
    ("afternoon", rx("afternoon|aftrnoon|noon|lunch time|dopahar|dopehar|dupahar|madhiyam", "दोपहर|மதியம்|பிற்பகல்|மத்தியானம்")),
    ("evening", rx("evening|evng|shaam|sham|maalai|malai|sayangalam", "शाम|மாலை|சாயங்காலம்")),
]
ANY_TIME = rx("any ?time|whenever|kabhi bhi|kisi bhi time|eppo venaalum", "कभी भी|किसी भी समय|எப்போது வேண்டுமானாலும்|எப்போ வேணாலும்")


PAST_OR_FUTURE = re.compile(norm("kal|parso|parson|कल|परसों|परसो"), re.I)
PAST_TENSE = rx("tha|thi|the|aaya|aya|gaya", "था|थी|थे|आया|गया")


def find_days(text, today):
    """Every distinct day mentioned, skipping ones the customer ruled out ("kal nahi, parso")."""
    found, rest = [], text

    def add(d, m):
        nonlocal rest
        before = text[max(0, m.start() - 12):m.start()]
        after = text[m.end():m.end() + 10]
        ruled_out = (re.search(rf"\b{NOT}\s+(?:on\s+)?$", before, re.I)
                     or re.match(rf"\s*(?:ko\s+)?{NOT}\b\s*(?:[,.;]|$|parso|aaj|kal)", after, re.I)
                     or re.match(norm(r"\s*(?:को\s+)?(?:नहीं|मत)\s*[,।.]") + r"|\s*(?:வேண்டாம்|இல்லை)", after))
        # "kal ghar pe nahi tha": kal/parso also mean yesterday, and the past tense gives it away.
        clause = re.split(r"[,.;।?!]", text[m.end():])[0]
        past = PAST_OR_FUTURE.fullmatch(m[0]) and PAST_TENSE.search(clause)
        if not (ruled_out or past) and d not in found:
            found.append(d)
        rest = rest[:m.start()] + " " * (m.end() - m.start()) + rest[m.end():]

    for offset, pattern in DAY_WORDS:
        for m in list(pattern.finditer(rest)):
            add(today + timedelta(days=offset), m)
    for m in list(re.finditer(r"\b(?:in|after)\s+(\d|one|two|three|a week)\s*(?:days?)?\b(?!\s*(?:am|pm|o))", rest, re.I)):
        word = m[1].lower()
        if "day" in m[0].lower() or word == "a week":
            add(today + timedelta(days={"one": 1, "two": 2, "three": 3, "a week": 7}.get(word) or int(word)), m)
    for m in list(re.finditer(r"\b(\d)\s*din\s*(?:baad|ke baad)\b", rest, re.I)):
        add(today + timedelta(days=int(m[1])), m)
    for m in list(rx("next week|agle hafte", "अगले हफ्ते|அடுத்த வாரம்").finditer(rest)):
        add(today + timedelta(days=7), m)
    month_names = "|".join(MONTHS)
    for m in list(re.finditer(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s+)?({month_names})[a-z]*\b|"
                              rf"\b({month_names})[a-z]*\s+(\d{{1,2}})(?:st|nd|rd|th)?\b|"
                              r"\b(\d{1,2})/(\d{1,2})\b|\b(\d{1,2})(?:st|nd|rd|th| tareekh| tarikh| तारीख)(?!\s*(?:floor|cross|main|street|block|lane|road))",
                              rest, re.I)):
        d = int(m[1] or m[4] or m[5] or m[7])
        mon = m[2] or m[3]
        month = MONTHS.index(mon.lower()) + 1 if mon else int(m[6]) if m[6] else today.month
        try:
            when = date(today.year, month, d)
            if when < today:  # "2nd" said on 30 Dec means 2 Jan
                when = (date(today.year + 1, month, d) if mon or m[6] else
                        date(today.year + today.month // 12, today.month % 12 + 1, d))
        except ValueError:
            continue
        add(when, m)
    for i, pattern in enumerate(WEEKDAY_WORDS):
        for m in list(pattern.finditer(rest)):
            add(today + timedelta(days=(i - today.weekday()) % 7), m)
    return found


def find_slots(text):
    found = [name for name, p in SLOT_WORDS
             if any(not re.search(rf"\b{NOT}\s+(?:in the\s+)?$", text[max(0, m.start() - 12):m.start()], re.I)
                    and not re.match(rf"\s*(?:ko\s+|mein\s+)?{NOT}\s*(?:[,.]|$)", text[m.end():m.end() + 12], re.I)
                    and not re.match(norm(r"\s*(?:को\s+|में\s+)?(?:नहीं|मत)|\s*வேண்டாம்"), text[m.end():m.end() + 14])
                    for m in p.finditer(text))]
    if not found:
        m = (re.search(r"\b(\d{1,2})(?::\d\d)?\s*(am|pm|baje|o'?clock)\b", text, re.I)
             or re.search(r"(\d{1,2})()\s*(?:बजे|மணி)", text))
        if m:
            h = int(m[1]) % 12 if m[2].lower() in ("am", "pm") else int(m[1])
            h += 12 if m[2].lower() == "pm" or (m[2].lower() != "am" and h < 8) else 0
            if 6 <= h < 21:
                found = ["morning" if h < 12 else "afternoon" if h < 16 else "evening"]
    if not found and ANY_TIME.search(text):
        found = ["morning"]
    return found


# --- Address --------------------------------------------------------------------------------------
PLACE = (r"flat|house|plot|sector|street|st|road|rd|lane|nagar|colony|apartments?|apts?|floor|block|cross|main|society|"
         r"building|bldg|tower|villa|makaan|makan|gali|mohalla|door|phase|layout|extension|enclave|vihar|marg|chowk")
PLACE_RX = rx(PLACE, "मकान|गली|नगर|फ्लैट|कॉलोनी|सेक्टर|मोहल्ला|प्लॉट|தெரு|நகர்|வீடு|பிளாட்|சாலை|காலனி")
ADDRESS_TALK = rx("address|pata|pin ?code|landmark|house no|ghar ka number|mugavari", "पता|पिनकोड|முகவரி|பின்கோடு|வீட்டு எண்")
LANDMARK_BEFORE = re.compile(r"^(?:and\s+)?(?:landmark(?:\s+is|\s+hai)?|near(?:by)?(?:\s+to)?|opposite(?:\s+to)?|opp\.?|behind|next to|beside|"
                             + norm("लैंडमार्क|அடையாளம்") + r")\s*[:\-]?\s*(.+)$", re.I)
LANDMARK_AFTER = re.compile(r"^(.+?)\s*(?:ke paas|ke pass|ke samne|ke saamne|ke peeche|" + norm("के पास|के सामने|के पीछे|அருகில்|பக்கத்தில்|எதிரில்")
                            + r")(?:\s*(?:hai|है))?$", re.I)
PIN_LABEL = r"(?:(?:my|the|new|correct|sahi)\s+)*(?:pin\s*code|pin|zip|" + norm("पिनकोड|पिन कोड|पिन|பின்கோடு|பின்") + r")"
PINCODE = re.compile(rf"(?:{PIN_LABEL}\s*(?:is|hai|:|-|=|{norm('है')})?\s*)?(?<![\d+])(\d{{3}}\s\d{{3}}|\d{{5,7}})(?!\d)", re.I)
LABELLED_PIN = re.compile(rf"{PIN_LABEL}\s*(?:is|hai|:|-|=|{norm('है')})?\s*(\d{{3}}\s\d{{3}}|\d{{1,9}})(?!\d)", re.I)
LEAD_IN = re.compile(
    r"^(?:(?:sorry|ok|okay|yes|no|haan|hi|hello|please|it is|it's|its|this is|my|the|new|correct|full|complete|sahi|naya|mera|"
    r"address|pata|is|hai|deliver to|deliver it to|send it to|send to|change it to|change to|update to|at|yeh|"
    + norm("मेरा|नया|सही|पूरा|पता|है|माफ कीजिए|என்|புதிய|சரியான|முகவரி|மன்னிக்கவும்") + r")(?=[\s:,.\-]|$)[\s:,.\-]*)+", re.I)
PROBLEM = rx("wrong|galat|missing|incorrect|incomplete|not correct|mistake|adhura", "गलत|अधूरा|தவறு|தவறான")


DELIVER = re.compile(r"^\W*(?:please )?(?:deliver|come|send|bring|kal|parso)\b", re.I)


def find_address(text, awaiting=None):
    """awaiting: the field we just asked for, so a bare answer like "SBI ATM" is understood."""
    out = {}
    m = LABELLED_PIN.search(text) or PINCODE.search(text)
    if m:
        out["pincode"] = re.sub(r"\s", "", m[1])
        text = text[:m.start()] + "," + text[m.end():]
    elif awaiting == "pincode" and (m := re.fullmatch(r"\D*(\d{1,9})\D*", text)):
        return {"pincode": m[1]}
    line = []
    # Split into sentences first so "The address is wrong." does not become part of the address.
    for sentence in re.split(r"(?<!\bno)(?<!\bopp)\.\s+|[।\n;?!]|\s+(?:and|then|aur)\s+(?=(?:please )?(?:deliver|come|send|bring|kal|parso)\b)", text, flags=re.I):
        if not re.search(r"\d", sentence) and (PROBLEM.search(sentence) or DELIVER.match(sentence)):
            continue  # "The address is wrong", "deliver tomorrow evening"
        for part in sentence.split(","):
            part = part.strip(" .:-")
            trimmed = LEAD_IN.sub("", part).strip(" .:-")
            if (m := LANDMARK_BEFORE.match(trimmed) or LANDMARK_AFTER.match(trimmed)):
                out.setdefault("landmark", m[1].strip(" .:-"))
                continue
            # "Flat 5 MG Road near SBI ATM" written without commas
            if (m := re.match(r"^(.*\S)\s+(?:near|landmark|opposite|opp|behind|next to)\s+(.+)$", trimmed, re.I)):
                trimmed = m[1]
                out.setdefault("landmark", m[2].strip(" .:-"))
            if trimmed:
                line.append(trimmed)
    joined = ", ".join(line)
    if re.search(r"\d", joined) and (PLACE_RX.search(joined) or out.get("pincode") or awaiting == "line1"):
        out["line1"] = joined
    elif awaiting == "landmark" and joined and "landmark" not in out and len(joined) < 80:
        out["landmark"] = joined
    return out


# --- Intent words ---------------------------------------------------------------------------------
STOP_ONLY = re.compile(r"^\W*(?:please\s+)?(?:stop|unsubscribe|opt[\s-]?out|" + norm("स्टॉप|ஸ்டாப்") + r")(?:\s+(?:please|pls|now|it|all))?\W*$", re.I)
OPT_OUT = rx(
    r"unsubscribe|opt me out|opt out|stop (?:messaging|texting|contacting|sending|these|all|the)?\s*(?:me|us)?\s*(?:messages?|msgs?|texts?|messaging|texting|contacting)|"
    r"(?:do not|don't|dont|never) (?:message|text|contact|msg)(?: me)?|remove my number|"
    r"(?:message|msg|messages|bhejna)\s+(?:bhejna\s+)?(?:band|bandh)\s+(?:karo|kar do|kijiye|karein)|"
    r"(?:message|msg|messages) mat (?:bhejo|karo|bhejna|karna)|message anuppa(?:thinga|dheenga| vendam)",
    "मैसेज (?:भेजना )?(?:बंद|बन्द) (?:करो|करें|कीजिए|कर दो)|मैसेज मत (?:भेजो|भेजिए|करो|कीजिए)|संदेश मत भेज|"
    "(?:மெசேஜ்|செய்தி|மெசேஜ|செய்திகள்) அனுப்ப(?: வேண்டாம்|ாதீர்கள்|ாதீங்க)|(?:மெசேஜ்|செய்திகளை) நிறுத்த")
ABUSE = rx(
    r"idiots?|useless|stupid|fools?|worst|go to hell|shut up|fuck\w*|f\*+k?|bastards?|bloody|shit|crap|scam(?:mers?)?|fraud|chor|cheaters?|"
    r"bekaar|bekar|bakwas|pagal|gadhe?|gadha|kutte|kutta|kamine|kamina|harami|saala|saale|sale log|chutiy\w*|madarchod|bhenchod|bc|mc|"
    r"dimaag mat|dimag mat|baar baar message|pareshan mat|stop wasting|waste of time|wasting my time|muttal|loosu",
    "बेकार|परेशान मत|दिमाग मत|पागल|बेवकूफ|कुत्ते|कमीने|हरामी|गधे|घटिया|चोर|बकवास|பயனற்ற|தொல்லை|முட்டாள்|லூசு|மோசமான|நாய்")
HUMAN = rx(r"(?:talk|speak|connect)(?: me)? (?:to|with) (?:an? |your |the )?(?:human|person|agent|someone|manager|supervisor|executive)|real person|customer care|call me|"
           r"mujhe call karo|call karo|call kijiye|insaan se baat", "कॉल कीजिए|कॉल करो|इंसान से बात|மனிதரிடம்|கால் பண்ணுங்க|அழைக்கவும்")
DISCOUNT = rx(r"discounts?|refunds?|cash ?back|coupon|offer price|free delivery|\d+ ?(?:%|percent) ?(?:off|kam)?|\d+ ?rs off|rupees off|"
              r"(?:price|paise|rate|daam) (?:kam|less)|kam karo|kam kar do|reduce the price|waive|compensation|chhoot|choot|thallupadi",
              r"छूट|डिस्काउंट|रिफंड|पैसे वापस|कम करो|தள்ளுபடி|டிஸ்கவுண்ட்|பணத்தைத் திரும்ப|ரீஃபண்ட்|\d+ ?%")
NO_CANCEL = rx(r"(?:do not|don't|dont|never|not) (?:want to )?(?:cancel|return)(?: it)?|(?:cancel|wapas|return) mat(?: karo| karna| kijiye)?|mat (?:karo |karna )?(?:cancel|wapas|return)(?: karo| karna)?|(?:cancel|return) nahi karna",
               "(?:रद्द|कैंसल|वापस) (?:मत|नहीं)|ரத்து செய்ய(?: வேண்டாம்|ாதீர்கள்)|திருப்பி அனுப்ப(?: வேண்டாம்|ாதீர்கள்)")
REFUSE = rx(
    r"(?:never|did not|didn't|didnt|not|haven't|have not) (?:order(?:ed)?|place(?:d)?|buy|bought)|not (?:my (?:order|parcel)|mine)|wrong (?:person|customer|number)|mera (?:order |parcel )?nahi(?:n)?(?: hai)?|cancel(?: it| the order| order| karo| kar do| kijiye)?|"
    r"(?:do not|don't|dont|no longer) (?:want|need)|not interested|return (?:it|the|this|karo|kar do|order)|return|take it back|stop (?:the |this )?delivery|"
    r"order (?:hi )?nahi(?:n)? ki(?:ya|ye|a)|nahi(?:n)? (?:mangwaya|mangaya|chahiye)|nahi(?:n)? lena|(?:chahiye|lena) nahi(?:n)?|wapas (?:le jao|kar do|karo|bhej do|le jaiye|bhejo)|"
    r"venda+m|order pannala|order pannale",
    "ऑर्डर (?:ही )?नहीं (?:किया|दिया)|नहीं (?:मंगाया|मँगाया|मंगवाया|मँगवाया|चाहिए|लेना)|मेरा (?:ऑर्डर |पार्सल )?नहीं|रद्द|कैंसल|वापस (?:ले|कर|भेज)|ऑर्डर नहीं|"
    "ஆர்டர் செய்யவில்லை|ஆர்டர் பண்ணல|வேண்டாம்|ரத்து|திருப்பி|கேன்சல்")
PREPAID = rx(r"upi|online|g ?pay|google pay|phone ?pe|paytm|prepaid|pre-paid|net ?banking|(?:credit |debit )?card|payment link|pay link|qr(?: code)?|pay now",
             "ऑनलाइन|यूपीआई|लिंक भेज|कार्ड से|ஆன்லைன|யுபிஐ|லிங்க்|கூகுள் பே|ஜிபே|போன்பே|பேடிஎம்|गूगल पे|जीपे|फोनपे|फोन पे|पेटीएम")
PREPAID_NO = rx(r"(?:do not|don't|dont|cannot|can't|cant|not|won't) (?:want to )?(?:pay |do )?(?:it )?(?:online|upi|prepaid)|(?:online|upi) (?:payment )?(?:nahi|nahin|mat|not)|no (?:online|upi)|order(?:ed)? online",
                "ऑनलाइन (?:भुगतान )?(?:नहीं|मत)|ஆன்லைனில் (?:வேண்டாம்|முடியாது|செலுத்த முடியாது)")
OFF_TOPIC = rx(r"cricket|match|score|ipl|weather|mausam|joke|movie|news|recommend|suggest|(?:accha|good|best) (?:phone|mobile|laptop)|prime minister|election|"
               r"poem|song|recipe|write (?:a|me)|who (?:won|are you)|kaun jeeta", "मैच|मौसम|चुटकुला|क्रिकेट|फिल्म|மேட்ச்|வானிலை|கிரிக்கெட்|ஜோக்|சினிமா")
YES_WORDS = (r"yes|yeah|yep|yup|ya|y|correct|right|ok|okay|okey|k|sure|confirm|confirmed|fine|perfect|great|done|good|please|it is|that is|that's|thats|all|"
             r"haan|han|ha|haa|haanji|ji|sahi|theek|thik|hai|bilkul|kar do|kardo|kar dijiye|karo|chalega|pakka|aama|aamaa|sari|seri|sir|madam|bhai|bhaiya|thanks|thank you|thats")
YES_INDIC = norm("हाँ|हां|हा|जी|सही|ठीक|है|बिल्कुल|बिलकुल|कर दो|कर दीजिए|कीजिए|पुष्टि|धन्यवाद|ஆமாம்|ஆமா|ஆம்|சரிதான்|சரியானது|சரி|உறுதி|நன்றி|ஓகே|ओके|यस")
YES = re.compile(rf"^(?:\W|\b(?:{YES_WORDS})\b|{YES_INDIC}|👍|✅|🙏)+$", re.I)
YES_START = re.compile(rf"^\W*(?:(?:{YES_WORDS})\b|{YES_INDIC})", re.I)
NO_START = re.compile(r"^\W*(?:no|nope|nah|nahi|nahin|nai|wrong|incorrect|not correct|galat|illai|illa|" + norm("नहीं|ना|गलत|இல்லை|இல்ல|தவறு") + r")(?=\W|$)", re.I)
NOT_RIGHT = rx("not (?:correct|right|ok|okay)|sahi nahi(?:n)?|theek nahi(?:n)?|galat hai|that's wrong|this is wrong", "सही नहीं|ठीक नहीं|गलत है|சரியில்லை|சரி இல்லை")


def understand(text, today, awaiting=None, in_address_flow=False):
    text = norm(text)
    if STOP_ONLY.match(text) or OPT_OUT.search(text):
        return Intent("opt_out")

    it = Intent()
    if ADDRESS_TALK.search(text) or in_address_flow or awaiting or PLACE_RX.search(text) or PINCODE.search(text):
        it.address = find_address(text, awaiting)
    # Street names must not be read as dates or intents ("MG Road near Monday Market").
    words = text if not it.address.get("line1") else " ".join(
        s for s in re.split(r"[.,;।\n]", text)
        if not any(s.strip() and s.strip() in v or v in s for k, v in it.address.items() if k != "pincode"))

    days, slots = find_days(words, today), find_slots(words)
    ambiguous = len(days) > 1 or len(slots) > 1
    it.day = days[0] if len(days) == 1 else None
    it.slot = slots[0] if len(slots) == 1 else None
    it.discount = bool(DISCOUNT.search(words))
    it.prepaid = bool(PREPAID.search(words)) and not PREPAID_NO.search(words)
    it.objects = bool(NO_START.match(text))
    it.agrees = bool(YES_START.match(text))
    keep = NO_CANCEL.search(words)
    it.refuse = bool(REFUSE.search(PREPAID_NO.sub(" ", NO_CANCEL.sub(" ", words))))
    if it.refuse and (days or slots or it.address.get("line1")):
        # "I don't want it tomorrow, come Monday": wants the parcel, but not that day.
        it.refuse = False
        ambiguous = ambiguous or not it.address.get("line1")
        it.day = it.slot = None
    if it.refuse:
        it.prepaid = False

    if OFF_TOPIC.search(words) and not (it.slot or it.address or it.prepaid or it.refuse or it.discount):
        it.day, ambiguous = None, False  # "who won today's match?" is not a request to deliver today

    if ambiguous:
        it.kind = "unclear"
    elif it.has_request:
        it.kind = "request"
    elif ABUSE.search(words) and not it.discount:
        it.kind = "abuse"
    elif HUMAN.search(words):
        it.kind = "human"
    elif it.discount:
        it.kind = "request"
    elif YES.match(text):
        it.kind = "affirm"
    elif NO_START.match(text) or NOT_RIGHT.search(text):
        it.kind = "deny"
    elif OFF_TOPIC.search(words):
        it.kind = "off_topic"
    elif keep:
        it.kind = "wants_it"
    return it
