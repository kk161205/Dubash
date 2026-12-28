"""Works out "within a week" and "by Friday" in code, because the model sometimes counts wrongly."""

import re
import unicodedata
from datetime import date, timedelta

COUNTS = {
    "a": 1,
    "one": 1,
    "ek": 1,
    "एक": 1,
    "two": 2,
    "do": 2,
    "दो": 2,
    "three": 3,
    "teen": 3,
    "तीन": 3,
    "four": 4,
    "chaar": 4,
    "char": 4,
    "चार": 4,
    "five": 5,
    "paanch": 5,
    "panch": 5,
    "पाँच": 5,
    "पांच": 5,
    "six": 6,
    "chhah": 6,
    "छह": 6,
    "छः": 6,
    "seven": 7,
    "saat": 7,
    "सात": 7,
    "eight": 8,
    "aath": 8,
    "आठ": 8,
    "nine": 9,
    "nau": 9,
    "नौ": 9,
    "ten": 10,
    "das": 10,
    "दस": 10,
    "fifteen": 15,
    "pandrah": 15,
    "पंद्रह": 15,
    "पन्द्रह": 15,
}
COUNT = rf"(?<![\w\u0900-\u097f])(\d{{1,3}}|{'|'.join(sorted(COUNTS, key=len, reverse=True))})"
WEEK = r"(?:weeks?|haft[ea]|हफ\u093c?्त[ेाों]+|सप्ताह)"
DAY = r"(?:days?|din|दिनों|दिन)"
UNIT = rf"\s+(?:({WEEK})|{DAY})"
WITHIN = [
    re.compile(rf"\b(?:within|in)(?: the)?(?: next)?\s+{COUNT}{UNIT}(?![\w\u0900-\u097f])", re.I),
    re.compile(
        rf"{COUNT}{UNIT}\s+(?:(?:के|ke)\s+)?(?:अंदर|अन्दर|भीतर|में|andar|bhitar|mein|me)"
        r"(?![\w\u0900-\u097f])",
        re.I,
    ),
]


# Also in Marathi, Bengali, Gujarati, Kannada, Malayalam, Odia, Punjabi, Tamil and Telugu.
WEEKDAYS = [
    unicodedata.normalize("NFC", names)
    for names in (
        "monday|somvaa?r|somwaa?r"
        "|सोमवार|সোমবার|સોમવાર|ಸೋಮವಾರ|തിങ്കളാഴ്|ସୋମବାର|ਸੋਮਵਾਰ|திங்கட்கிழமை|திங்கள்கிழமை|సోమవార",
        "tuesday|mangal ?vaa?r|mangal ?waa?r"
        "|मंगलवार|मंगळवार|মঙ্গলবার|મંગળવાર|ಮಂಗಳವಾರ|ചൊവ്വാഴ്|ମଙ୍ଗଳବାର|ਮੰਗਲਵਾਰ"
        "|செவ்வாய்க்கிழமை|செவ்வாய்கிழமை|మంగళవార",
        "wednesday|budh ?vaa?r|budh ?waa?r"
        "|बुधवार|বুধবার|બુધવાર|ಬುಧವಾರ|ബുധനാഴ്|ବୁଧବାର|ਬੁੱਧਵਾਰ|ਬੁਧਵਾਰ|புதன்கிழமை|బుధవార",
        "thursday|guru ?vaa?r|guru ?waa?r|veer ?vaa?r|brihaspati ?vaa?r"
        "|गुरुवार|गुरूवार|बृहस्पतिवार|বৃহস্পতিবার|ગુરુવાર|ગુરૂવાર|ಗುರುವಾರ|വ്യാഴാഴ്"
        "|ଗୁରୁବାର|ਵੀਰਵਾਰ|வியாழக்கிழமை|గురువార",
        "friday|shukra ?vaa?r|shukra ?waa?r|shukar ?vaa?r|jumm?a\\b"
        "|शुक्रवार|শুক্রবার|શુક્રવાર|ಶುಕ್ರವಾರ|വെള്ളിയാഴ്|ଶୁକ୍ରବାର|ਸ਼ੁੱਕਰਵਾਰ|ਸ਼ੁਕਰਵਾਰ"
        "|வெள்ளிக்கிழமை|శుక్రవార",
        "saturday|shani ?vaa?r|shani ?waa?r|shanichar"
        "|शनिवार|শনিবার|શનિવાર|ಶನಿವಾರ|ശനിയാഴ്|ଶନିବାର|ਸ਼ਨੀਵਾਰ|ਸ਼ਨਿੱਚਰਵਾਰ|சனிக்கிழமை|శనివార",
        "sunday|ravi ?vaa?r|ravi ?waa?r|it ?vaa?r|it ?waa?r"
        "|रविवार|इतवार|রবিবার|રવિવાર|ಭಾನುವಾರ|ഞായറാഴ്|ରବିବାର|ਐਤਵਾਰ"
        "|ஞாயிற்றுக்கிழமை|ఆదివార",
    )
]
# "Until" or "within" in the other languages. Some of them join it to the name of the day.
UNTIL = unicodedata.normalize("NFC", "पर्यंत|মধ্যে|સુધી|પહેલા|ಳಗೆ|കം|മുമ്പ്|മുൻപ്|ସୁଦ୍ଧା|ਤੱਕ|ਤਕ|க்குள்|లోపు|లోగా|లోపల")
BY_WEEKDAY = [
    re.compile(
        rf"\b(?:by|before|till|until)\s+(?:(?:the|next|this|coming|agle|is)\s+)*(?:{names})\b"
        rf"|(?:{names})\s+(?:तक|tak|se pehle|से पहले)"
        rf"|(?:{names})[\u0900-\u0d7f]{{0,8}}?\s*(?:{UNTIL})",
        re.I,
    )
    for names in WEEKDAYS
]


def day_within(words: str, today: date) -> date | None:
    """The last day of "within 5 days", "एक हफ़्ते में" or "by Friday", or None if nothing like
    it was said. "By Friday", said on a Friday, means the next one."""
    words = unicodedata.normalize("NFC", words)
    for pattern in WITHIN:
        found = pattern.search(words)
        if found:
            count = found[1].lower()
            number = int(count) if count.isdecimal() else COUNTS[count]
            return today + timedelta(days=number * (7 if found[2] else 1))
    for weekday, pattern in enumerate(BY_WEEKDAY):
        if pattern.search(words):
            return today + timedelta(days=(weekday - today.weekday() - 1) % 7 + 1)
    return None


# In Hindi, Marathi, Bengali, Gujarati, Kannada, Malayalam, Odia, Punjabi, Tamil and Telugu.
MONTHS = [
    "jan(?:uary)?|जनवरी|जानेवारी|জানুয়ারি|জানুয়ারী|જાન્યુઆરી|ಜನವರಿ|ജനുവരി|ଜାନୁଆରୀ|ଜାନୁଆରି|ਜਨਵਰੀ|ஜனவரி|జనవరి",
    "feb(?:ruary)?|फ़रवरी|फरवरी|फेब्रुवारी|ফেব্রুয়ারি|ফেব্রুয়ারী|ફેબ્રુઆરી|ಫೆಬ್ರವರಿ|ഫെബ്രുവരി|ଫେବୃଆରୀ|ଫେବ୍ରୁଆରୀ"
    "|ਫ਼ਰਵਰੀ|ਫਰਵਰੀ|பிப்ரவரி|ఫిబ్రవరి",
    "mar(?:ch)?|मार्च|মার্চ|માર્ચ|ಮಾರ್ಚ್|മാർച്ച്|ମାର୍ଚ୍ଚ|ਮਾਰਚ|மார்ச்|మార్చి",
    "apr(?:il)?|अप्रैल|एप्रिल|এপ্রিল|એપ્રિલ|ಏಪ್ರಿಲ್|ഏപ്രിൽ|ଏପ୍ରିଲ|ਅਪ੍ਰੈਲ|ஏப்ரல்|ఏప్రిల్",
    "may|मई|मे|মে|મે|ಮೇ|മേയ്|മെയ്|ମଇ|ମେ|ਮਈ|மே|మే",
    "june?|जून|জুন|જૂન|ಜೂನ್|ജൂൺ|ଜୁନ|ਜੂਨ|ஜூன்|జూన్",
    "july?|जुलाई|जुलै|জুলাই|જુલાઈ|ಜುಲೈ|ജൂലൈ|ଜୁଲାଇ|ਜੁਲਾਈ|ஜூலை|జూలై|జులై",
    "aug(?:ust)?|अगस्त|ऑगस्ट|আগস্ট|ઑગસ્ટ|ઓગસ્ટ|ಆಗಸ್ಟ್|ഓഗസ്റ്റ്|ആഗസ്റ്റ്|ଅଗଷ୍ଟ|ਅਗਸਤ|ஆகஸ்ட்|ఆగస్ట్|ఆగస్టు",
    "sept?(?:ember)?|सितंबर|सितम्बर|सप्टेंबर|সেপ্টেম্বর|સપ્ટેમ્બર|ಸೆಪ್ಟೆಂಬರ್|സെപ്റ്റംബർ|ସେପ୍ଟେମ୍ବର|ਸਤੰਬਰ"
    "|செப்டம்பர்|సెప్టెంబర్",
    "oct(?:ober)?|अक्टूबर|अक्तूबर|ऑक्टोबर|অক্টোবর|ઑક્ટોબર|ઓક્ટોબર|ಅಕ್ಟೋಬರ್|ഒക്ടോബർ|ଅକ୍ଟୋବର|ਅਕਤੂਬਰ|அக்டோபர்|అక్టోబర్",
    "nov(?:ember)?|नवंबर|नवम्बर|नोव्हेंबर|নভেম্বর|નવેમ્બર|ನವೆಂಬರ್|നവംബർ|ନଭେମ୍ବର|ਨਵੰਬਰ|நவம்பர்|నవంబర్",
    "dec(?:ember)?|दिसंबर|दिसम्बर|डिसेंबर|ডিসেম্বর|ડિસેમ્બર|ಡಿಸೆಂಬರ್|ഡിസംബർ|ଡିସେମ୍ବର|ਦਸੰਬਰ|டிசம்பர்|డిసెంబర్",
]
# "5 January", "5th January", "January 5" and "5 জানুয়ারির". A short name such as "may" or
# "मे" must end there, so that "5 में" is not a date in May.
DATES = [
    re.compile(
        rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th|শে|ই|লা|রা|ঠা)?[\s-]+(?:{names})(?!{ending})"
        rf"|(?<![a-z])(?:{names})\s*(\d{{1,2}})(?!\d)",
        re.I,
    )
    for names, ending in (
        (unicodedata.normalize("NFC", names), "[a-z]" if at != 4 else r"[a-z\u0900-\u0d7f]")
        for at, names in enumerate(MONTHS)
    )
]


RELATIVE = [
    (2, r"\bday after tomorrow\b|\bparso\w*\b|परसों|परवा|পরশু"),
    (
        1,
        r"\b(?:tomorrow|tmrw|tmr|kal)\b|(?<![\u0900-\u0963])कल(?![\u0900-\u0963])"
        r"|उद्या|আগামীকাল|কাল(?![\u0980-\u09ff])"
        r"|நாளை|రేపు|ನಾಳೆ|നാളെ|આવતીકાલે|કાલે|ਕੱਲ੍ਹ|ਭਲਕੇ|ଆସନ୍ତାକାଲି",
    ),
    (
        0,
        r"\b(?:today|tonight|aaj)\b|(?<![\u0900-\u0963])आज(?![\u0900-\u0963])"
        r"|আজ|இன்று|ఈరోజు|ಇಂದು|ഇന്ന്|આજે|ਅੱਜ",
    ),
]


FEW = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "ek": 1, "do": 2, "teen": 3, "char": 4,
    "chaar": 4, "paanch": 5, "एक": 1, "दो": 2, "तीन": 3, "चार": 4, "पाँच": 5, "पांच": 5,
}  # fmt: skip
# "Do din lagenge" and "in 3 days". "7 days replacement" is no such day.
IN_DAYS = re.compile(
    rf"(?:\b(?:in|within|takes?|need) )?(?<![\w\u0900-\u0963.])(\d{{1,2}}|{'|'.join(FEW)})\s*"
    r"(?:din|दिन|days?)\s+(?:lag|mein|me\b|ke andar|ke bheetar|baad|में|लग|के अंदर|के भीतर|बाद)"
    rf"|\b(?:in|within|takes?|need) (?:about |only )?(\d{{1,2}}|{'|'.join(FEW)}) days?\b",
    re.IGNORECASE,
)


# "कल" is also yesterday. "Yesterday's rate is over" names no day.
OF_THE_RATE = re.compile(
    r"(?:\b(?:kal|aaj|parson)|(?<![\u0900-\u0963])(?:कल|आज|परसों))\s+(?:ka|ke|ki|wala|का|के|की|वाला)\s+"
    r"(?:(?:to|तो|हमारा|मेरा)\s+)?(?:rate|price|bhaa?[vw]|daam|offer|रेट|भाव|दाम|ऑफ़र|ऑफर|प्राइस)",
    re.IGNORECASE,
)


def day_relative(words: str, today: date) -> date | None:
    """ "Tomorrow", if no other day is named."""
    words = OF_THE_RATE.sub(" ", unicodedata.normalize("NFC", words))
    if found := IN_DAYS.search(words):
        said = (found[1] or found[2]).lower()
        return today + timedelta(days=int(said) if said.isdigit() else FEW[said])
    for days, names in RELATIVE:
        if re.search(names, words, re.IGNORECASE):
            return today + timedelta(days=days)
    return None


# "2 tareekh tak", "दूसरी तारीख" and "by the 2nd": the next day with that number.
ORDINALS = {
    "pehli": 1, "पहली": 1, "doosri": 2, "dusri": 2, "दूसरी": 2, "teesri": 3, "tisri": 3, "तीसरी": 3,
    "chauthi": 4, "चौथी": 4, "paanchvi": 5, "पाँचवीं": 5, "पांचवीं": 5,
}  # fmt: skip
IN_WORDS = {word: count for word, count in COUNTS.items() if word != "a"} | ORDINALS
DAY_OF_MONTH = re.compile(
    rf"(?<![\w\u0900-\u0963.,])(\d{{1,2}}|{'|'.join(sorted(IN_WORDS, key=len, reverse=True))})"
    r"(?:st|nd|rd|th)?\s*(?:ta+r[ie]+kh|तारीख़?|तारीख़?)"
    r"|\b(?:by|on|before|till|until)\s+(?:the\s+)?(\d{1,2})(?:st|nd|rd|th)\b(?!\s*(?:floor|time|shop|street))",
    re.IGNORECASE,
)


def _next_with_number(number: int, today: date) -> date | None:
    for ahead in range(62):
        day = today + timedelta(days=ahead)
        if day.day == number:
            return day
    return None


def day_named(words: str, today: date) -> date | None:
    """The date in "by 5 January", if the request names one date and no other."""
    words = unicodedata.normalize("NFC", words)
    days = set()
    for month, pattern in enumerate(DATES, 1):
        for before, after in pattern.findall(words):
            try:
                day = date(today.year, month, int(before or after))
                days.add(day if day >= today else day.replace(year=today.year + 1))
            except ValueError:
                pass
    if not days:
        for digits, ordinal in DAY_OF_MONTH.findall(words):
            said = (digits or ordinal).lower()
            number = int(said) if said.isdecimal() else IN_WORDS[said]
            if day := _next_with_number(number, today):
                days.add(day)
    return days.pop() if len(days) == 1 else None


def weekday_named(words: str, today: date) -> date | None:
    """The next Friday for "शुक्रवारपर्यंत", if the request names one weekday and no other."""
    words = unicodedata.normalize("NFC", words)
    found = {at for at, names in enumerate(WEEKDAYS) if re.search(names, words, re.I)}
    if len(found) != 1:
        return None
    return today + timedelta(days=(found.pop() - today.weekday() - 1) % 7 + 1)


def day_said(words: str, today: date, guess: date) -> date:
    """The one date or weekday that somebody named, or `guess` if that fits the words too."""
    named = day_named(words, today)
    if named:
        return named
    day = weekday_named(words, today)
    if not day or guess.weekday() == day.weekday():
        return guess
    if re.search(rf"(?<!\d){guess.day}(?!\d)", words):
        return guess
    return day
