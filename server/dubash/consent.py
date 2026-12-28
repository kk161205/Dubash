"""Reads a yes or a no to an offer, in 11 languages.

A yes orders something, so it counts only if nothing else is said. "Ok, that is too expensive"
has a yes word in it and is not a yes. Any word that is not known here makes the answer unclear,
and then Dubash asks again.
"""

import re
import unicodedata

from .desk.offers import SAID_NO

NO = re.compile(
    # Only a first "ना" is a no. "कर दो ना" is a friendly yes.
    r"\bcancel\b|\bstop\b|\bdon.?t\b|\bnever\b|रुको|(?<![\u0900-\u0963])मत |रद्द|रहने द"
    r"|^\W*(?:जी\W+|ji\W+)?(?:ना|na|naa)(?![\w\u0900-\u0963])"
    r"|নয়|(?<!\S)না(?![^\s.,!?।])|નહીં|(?<!\S)ના(?![^\s.,!?।])"
    r"|ಇಲ್ಲ|ಬೇಡ|ഇല്ല|വേണ്ട|नको|नाही|ନାହିଁ|(?<!\S)ନା(?![^\s.,!?।])|ਨਹੀਂ|(?<!\S)ਨਾ(?![^\s.,!?।])"
    r"|இல்லை|வேண்டாம்|లేదు|వద్దు",
    re.IGNORECASE,
)

# Each of these is a yes to "Shall I go ahead?".
YES = """
yes|yeah|yep|yup|ok|okay|sure|go ahead|go for it|do it|book it|order it|confirm it|please do
sounds good|that works|i agree|i accept|approved|take it|i'll take it|i will take it|buy it|get it
let's do it|go with it|place the order|proceed|deal|done deal
haan|han|theek hai|thik hai|kar do|kardo|kar dijiye|bilkul|pakka|aage badho|le lo|order kar do
order karo|book kar do|book karo|book kar dijiye|final karo|final kar do|pakka karo|pakka kar do
हाँ|हां|ठीक है|ठीक|कर दो|कर दीजिए|कर दीजिये|कर दें|करो|कीजिए|आगे बढ़ो|आगे बढ़िए|आगे बढ़ें|बढ़ो|बढ़िए
मंज़ूर|मंजूर|मंज़ूर है|बिल्कुल|बिलकुल|पक्का|पक्का करो|पक्का कर दो|बुक कर दो
बुक करो|बुक कर दीजिए|ऑर्डर करो|ऑर्डर कर दो|ऑर्डर कर दीजिए|फ़ाइनल करो|फाइनल करो|फ़ाइनल कर दो|फाइनल कर दो
ले लो|ले लीजिए
पक्का कीजिए|पक्का कर दीजिए|पक्का कर दें|पक्का करें|कन्फर्म करो|कन्फर्म कर दो|कन्फर्म कीजिए
कन्फर्म कर दीजिए|कंफर्म करो|कंफर्म कर दो|कंफर्म कर दीजिए|कंफर्म कीजिए|ऑर्डर कीजिए|बुक कीजिए|मँगा लो|मंगा लो
হ্যাঁ|হ্যা|ঠিক আছে|করুন|করো|করে দিন|করে দাও|করে ফেলুন|করে ফেলো|এগিয়ে যান|এগিয়ে যাও|নিশ্চিত|নিশ্চিত করুন
নিশ্চিত করো|নিশ্চিত করে দিন|পাকা করুন|পাকা করো|পাকা করে দিন|পাকা করে ফেলুন|কনফার্ম|কনফার্ম করুন
কনফার্ম করো
কনফার্ম করে দিন|অর্ডার করুন|অর্ডার করো|অর্ডার করে দিন|অর্ডার দিন|অর্ডার দিয়ে দিন|বুক করুন|বুক করে দিন
নিয়ে নিন
অবশ্যই
હા|બરાબર|બરાબર છે|ઠીક છે|કરો|કરી દો|કરી નાખો|આગળ વધો|પાક્કું|પાકું|પાક્કું કરો|પાકું કરો|પાક્કું કરી દો
પાકું કરી દો
નક્કી કરો|નક્કી કરી દો|કન્ફર્મ|કન્ફર્મ કરો|કન્ફર્મ કરી દો|ઓર્ડર કરો|ઓર્ડર કરી દો|ઓર્ડર આપી દો|બુક કરો
બુક કરી દો|લઈ લો
ಹೌದು|ಹೂಂ|ಸರಿ|ಮಾಡಿ|ಮಾಡಿಬಿಡಿ|ಮುಂದುವರಿಸಿ|ಮುಂದುವರಿಯಿರಿ|ಖಚಿತ|ಖಚಿತಪಡಿಸಿ|ಖಚಿತ ಪಡಿಸಿ|ಖಚಿತ ಮಾಡಿ|ದೃಢಪಡಿಸಿ|ಖಂಡಿತ
ಪಕ್ಕಾ|ಪಕ್ಕಾ ಮಾಡಿ|ಕನ್ಫರ್ಮ್|ಕನ್ಫರ್ಮ್ ಮಾಡಿ|ಕನ್‌ಫರ್ಮ್ ಮಾಡಿ|ಆರ್ಡರ್ ಮಾಡಿ|ಬುಕ್ ಮಾಡಿ|ತೆಗೆದುಕೊಳ್ಳಿ
അതെ|ശരി|ചെയ്യൂ|ചെയ്തോളൂ|മുന്നോട്ട് പോകൂ|ഉറപ്പിക്കൂ|ഉറപ്പിച്ചോളൂ|ഉറപ്പാക്കൂ|ഉറപ്പിക്കാം|ഉറപ്പ്|തീർച്ചയായും
സ്ഥിരീകരിക്കൂ|കൺഫേം|കൺഫേം ചെയ്യൂ|കൺഫേം ചെയ്തോളൂ|കൺഫോം ചെയ്യൂ|ഓർഡർ ചെയ്യൂ|ഓർഡർ ചെയ്തോളൂ|ബുക്ക് ചെയ്യൂ|വാങ്ങിക്കോളൂ
हो|होय|चालेल|ठीक आहे|करा|करून टाका|पुढे जा|पक्कं|पक्के|पक्कं करा|पक्के करा|पक्का करा|पक्कं करून टाका|नक्की|नक्की करा
कन्फर्म|कन्फर्म करा|कन्फर्म करून टाका|कंफर्म करा|निश्चित करा|ऑर्डर करा|ऑर्डर द्या|ऑर्डर देऊन टाका|बुक करा|घेऊन टाका
ହଁ|ଠିକ୍ ଅଛି|ଠିକ ଅଛି|ଠିକ୍|କରନ୍ତୁ|କରିଦିଅନ୍ତୁ|କରି ଦିଅନ୍ତୁ|ଆଗକୁ ବଢ଼ନ୍ତୁ|ନିଶ୍ଚିତ|ନିଶ୍ଚିତ କରନ୍ତୁ|ନିଶ୍ଚିତ କରିଦିଅନ୍ତୁ
ନିଶ୍ଚୟ|ପକ୍କା|ପକ୍କା କରନ୍ତୁ|ପକ୍କା କରିଦିଅନ୍ତୁ|କନଫର୍ମ|କନଫର୍ମ କରନ୍ତୁ|କନ୍‌ଫର୍ମ କରନ୍ତୁ|ଅର୍ଡର କରନ୍ତୁ|ଅର୍ଡର ଦିଅନ୍ତୁ|ବୁକ୍ କରନ୍ତୁ
ਹਾਂ|ਠੀਕ ਹੈ|ਠੀਕ|ਕਰੋ|ਕਰ ਦਿਓ|ਕਰ ਦੋ|ਅੱਗੇ ਵਧੋ|ਪੱਕਾ|ਪੱਕਾ ਕਰੋ|ਪੱਕਾ ਕਰ ਦਿਓ|ਪੱਕਾ ਕਰ ਦੋ|ਕਨਫਰਮ|ਕਨਫਰਮ ਕਰੋ|ਕਨਫਰਮ ਕਰ ਦਿਓ
ਆਰਡਰ ਕਰੋ|ਆਰਡਰ ਕਰ ਦਿਓ|ਬੁੱਕ ਕਰੋ|ਬੁੱਕ ਕਰ ਦਿਓ|ਲੈ ਲਓ|ਲੈ ਲਵੋ|ਬਿਲਕੁਲ
ஆம்|ஆமா|ஆமாம்|சரி|செய்யுங்கள்|செய்யுங்க|செய்|பண்ணுங்க|பண்ணுங்கள்|பண்ணிடுங்க|செய்துவிடுங்கள்|செஞ்சிடுங்க
உறுதி|உறுதி செய்யுங்கள்|உறுதி செய்யுங்க|உறுதி பண்ணுங்க|உறுதிப்படுத்துங்கள்|உறுதிப்படுத்துங்க|உறுதியாக|கண்டிப்பாக
கன்ஃபார்ம்|கன்ஃபார்ம் பண்ணுங்க|கன்ஃபார்ம் செய்யுங்கள்|கன்பார்ம் பண்ணுங்க|கன்பர்ம் பண்ணுங்க|கன்ஃபர்ம் பண்ணுங்க
ஆர்டர் பண்ணுங்க|ஆர்டர் செய்யுங்கள்|ஆர்டர் செய்யுங்க|புக் பண்ணுங்க|புக் செய்யுங்கள்|வாங்குங்க|வாங்கிடுங்க|முன்னேறுங்கள்
అవును|సరే|చేయండి|చెయ్యండి|చేసేయండి|చేసెయ్యండి|కానివ్వండి|ముందుకు వెళ్ళండి|ముందుకు వెళ్లండి|కన్ఫర్మ్
కన్ఫర్మ్ చేయండి|కన్ఫర్మ్ చెయ్యండి|కన్ఫర్మ్ చేసేయండి|కన్ఫామ్ చేయండి|ఖాయం|ఖాయం చేయండి|ఖరారు చేయండి|ఖచ్చితంగా
నిర్ధారించండి|పక్కా|పక్కా చేయండి|ఆర్డర్ చేయండి|ఆర్డర్ చెయ్యండి|ఆర్డర్ చేసేయండి|బుక్ చేయండి|తీసుకోండి
"""
# Each of these ends the job, whatever is on the table: "leave it", "I don't need it".
LEAVE = """
leave it|leave that|leave this|leave it be|forget it|forget that|forget about it|cancel
cancel it|cancel that|stop
stop it|drop it|drop that|skip it|never mind|nevermind|no need|not needed|not interested
let it be|let it go
i don't want it|i don't need it|don't want it|don't need it|dont want it|dont need it
i don't want it anymore
rehne do|rahne do|rehne dijiye|rehne de|chhodo|chodo|chhod do|chod do|chhod dijiye|jaane do
jane do|cancel karo
cancel kar do|cancel kar dijiye|band karo|nahi chahiye|nahin chahiye|zaroorat nahi|zarurat nahi
रहने दो|रहने दीजिए|रहने दीजिये|रहने दें|रहने दे|छोड़ो|छोड़ दो|छोड़िए|छोड़ दीजिए|छोड़ें|जाने दो|जाने दीजिए|जाने दें
बंद करो
बंद कर दो|बंद कर दीजिए|रद्द करो|रद्द कर दो|रद्द कर दीजिए|रद्द करें|कैंसल करो|कैंसल कर दो|कैंसल कर दीजिए|कैंसिल करो
कैंसिल कर दो|कैंसिल कर दीजिए|नहीं चाहिए|नही चाहिए|ज़रूरत नहीं|जरूरत नहीं|ज़रूरत नहीं है|जरूरत नहीं है|रुको|रुक जाओ
থাক|ছেড়ে দিন|ছেড়ে দাও|বাদ দিন|বাদ দাও|লাগবে না|দরকার নেই|বাতিল|বাতিল করুন|বাতিল করো|বাতিল করে দিন
চাই না|থামো|থামুন
રહેવા દો|છોડો|છોડી દો|જવા દો|નથી જોઈતું|જરૂર નથી|રદ કરો|રદ કરી દો|બંધ કરો|કેન્સલ કરો|કેન્સલ કરી દો
ಬಿಡಿ|ಬಿಟ್ಟುಬಿಡಿ|ಬಿಟ್ಟು ಬಿಡಿ|ಇರಲಿ ಬಿಡಿ|ಬೇಡ|ಬೇಡ ಬಿಡಿ|ಅಗತ್ಯವಿಲ್ಲ|ರದ್ದು ಮಾಡಿ|ಕ್ಯಾನ್ಸಲ್ ಮಾಡಿ|ನಿಲ್ಲಿಸಿ
വിട്ടേക്കൂ|വിട്ടേക്ക്|വിട്ടുകളയൂ|വേണ്ട|പോട്ടെ|ആവശ്യമില്ല|റദ്ദാക്കൂ|ക്യാൻസൽ ചെയ്യൂ|നിർത്തൂ
राहू द्या|राहू दे|राहूद्या|सोडा|सोडून द्या|जाऊ द्या|जाऊ दे|नको|गरज नाही|रद्द करा|कॅन्सल करा|बंद करा|थांबा
ଛାଡ଼ନ୍ତୁ|ଛାଡ଼ିଦିଅନ୍ତୁ|ଛାଡ଼ି ଦିଅନ୍ତୁ|ଥାଉ|ରହିବାକୁ ଦିଅନ୍ତୁ|ଦରକାର ନାହିଁ|ବାତିଲ କରନ୍ତୁ|ବନ୍ଦ କରନ୍ତୁ|କ୍ୟାନ୍ସଲ କରନ୍ତୁ
ਰਹਿਣ ਦਿਓ|ਰਹਿਣ ਦੋ|ਛੱਡੋ|ਛੱਡ ਦਿਓ|ਛੱਡ ਦੋ|ਜਾਣ ਦਿਓ|ਨਹੀਂ ਚਾਹੀਦਾ|ਲੋੜ ਨਹੀਂ|ਰੱਦ ਕਰੋ|ਰੱਦ ਕਰ ਦਿਓ|ਬੰਦ ਕਰੋ|ਕੈਂਸਲ ਕਰੋ|ਕੈਂਸਲ ਕਰ ਦਿਓ
விடுங்க|விடுங்கள்|விட்டுடுங்க|விட்டுவிடுங்கள்|விட்டு விடுங்கள்|விடு|வேண்டாம்|வேண்டாம் விடுங்க|தேவையில்லை|தேவை இல்லை
ரத்து செய்யுங்கள்|ரத்து செய்யுங்க|கேன்சல் பண்ணுங்க|கேன்சல் செய்யுங்கள்|நிறுத்துங்கள்|நிறுத்துங்க
వదిలేయండి|వదిలెయ్యండి|వదిలేయ్|వదిలెయ్|వద్దు|వద్దులే|వద్దులేండి|ఉండనివ్వండి|అవసరం లేదు|రద్దు చేయండి|క్యాన్సిల్ చేయండి|ఆపండి|ఆపేయండి
"""
# Words around it that change nothing: "no, leave it for now".
NO_WORDS = """
no|nope|nah|for now|for today|today|yaar|please|sorry|just|then|all|everything|the order|the job
it all|na|nahi|nahin|abhi|अभी के लिए
नहीं|नही|जी नहीं|अभी|आज|फ़िलहाल|फिलहाल|यार|भाई|सब|इसे|अब|না|এখন|আজ|ના|હમણાં|ಇಲ್ಲ|ಈಗ|ഇല്ല|ഇപ്പോൾ|नाही|आता
ନା|ନାହିଁ|ଏବେ|ਨਹੀਂ|ਨਾ|ਹੁਣ
இல்லை|இப்போது|இப்ப|లేదు|ఇప్పుడు
"""
# These also just mean "I heard you", so with a thank-you they may end the talk.
ONLY_HEARD = "ok|okay|sure|theek hai|thik hai|ठीक है|ठीक"
THANKS = "thanks|thank you|धन्यवाद|शुक्रिया|dhanyavaad|shukriya"
# Polite words that change nothing about a yes. On their own they are no answer.
FILLERS = """
please|thanks|thank you|dubash|then|now|and|it|that|this|with it|with that|with this|for it|for me
all right|just|of course
fine|great|good|perfect|that's fine|that is fine|it's fine|it is fine|that's good|that is good
the offer|this offer|that offer|the deal|this deal|that deal|the order
ji|acha|achha|accha|chalo|na|to
जी|अच्छा|चलो|चलिए|ना|तो|प्लीज़|प्लीज|धन्यवाद|शुक्रिया|दुभाष|इसे|इसको|यह|ये|अभी|बहुत अच्छा|सही है
জি|ধন্যবাদ|જી|આભાર|અવશ્ય|ધન્યવાદ|ಧನ್ಯವಾದ|ದಯವಿಟ್ಟು|നന്ദി|ദയവായി|धन्यवाद|कृपया|ଧନ୍ୟବାଦ|ଆଜ୍ଞା
ਜੀ|ਧੰਨਵਾਦ|நன்றி|தயவுசெய்து|ధన్యవాదాలు|దయచేసి|అండి
"""


def _plain(text: str) -> str:
    """Small letters and single spaces, without marks such as commas."""
    # NFKD would split letters, and NFC writes "ढ़" in one way only.
    text = unicodedata.normalize("NFC", text).lower().replace("’", "'")
    return " ".join(re.sub(r"[^\w\s'\u0900-\u0963\u0970-\u0d7f\u200c\u200d]", " ", text).split())


def _phrases(text: str) -> list[str]:
    return sorted(
        (_plain(one) for line in text.split("\n") for one in line.split("|") if one), key=len
    )[::-1]


_YES, _FILLERS = _phrases(YES), _phrases(FILLERS)
_LEAVE, _NO_WORDS = _phrases(LEAVE), _phrases(NO_WORDS)
_ONLY_HEARD, _THANKS = _phrases(ONLY_HEARD), _phrases(THANKS)


def _without(words: str, phrases: list[str]) -> str:
    """The words that are left. "|" marks where something was, so that no new phrase appears."""
    words = f" {words} "
    for phrase in phrases:
        while f" {phrase} " in words:
            words = words.replace(f" {phrase} ", " | ")
    return words.strip()


def leaves_it(words: str) -> bool:
    """ "Leave it", with nothing else that would need an answer."""
    said = _plain(words)
    left = _without(said, _LEAVE)
    if left == said or "?" in words:
        return False
    return not _without(left, [*_NO_WORDS, *_FILLERS, *_phrases(ONLY_HEARD)]).strip("| ")


def says_yes(words: str) -> bool | None:
    """True or False for a clear answer, and None for anything else."""
    if NO.search(words) or SAID_NO.search(words) or leaves_it(words):
        return False
    if "?" in words:
        return None
    said = _plain(words)
    left = _without(said, _YES)
    if left == said or not said:
        return None
    if _without(said, _THANKS) != said and _without(_without(said, _ONLY_HEARD), _YES) == _without(
        said, _ONLY_HEARD
    ):
        return None  # "Ok, thanks" may be a goodbye.
    return True if not _without(left, _FILLERS).replace("|", "").strip() else None
