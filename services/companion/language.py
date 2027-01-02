"""Languages: which one to answer in, and danger words in all of them.

Danger words are always checked in every language, whatever the person chose, in their
own script and in the common English-letter spelling. A native speaker must review the
wording here before it is used with real patients.
"""
import json
import re
import unicodedata
from pathlib import Path

NAMES = {"en-IN": "English", "hi-IN": "हिन्दी", "ta-IN": "தமிழ்", "te-IN": "తెలుగు", "kn-IN": "ಕನ್ನಡ",
         "ml-IN": "മലയാളം", "mr-IN": "मराठी", "bn-IN": "বাংলা", "gu-IN": "ગુજરાતી", "pa-IN": "ਪੰਜਾਬੀ"}
ORDER = ("hi-IN", "ta-IN", "te-IN", "kn-IN")
_built_in = json.loads((Path(__file__).parent / "translations.json").read_text(encoding="utf-8"))
# {language: {English text: translation}} for the text of the hospital starting points
READY = {code: {source: row[i] for source, row in _built_in["texts"].items()} for i, code in enumerate(ORDER)}
SAMPLES = _built_in["samples"]
SCRIPTS = {"DEVANAGARI": "hi-IN", "TAMIL": "ta-IN", "TELUGU": "te-IN", "KANNADA": "kn-IN", "MALAYALAM": "ml-IN",
           "BENGALI": "bn-IN", "GUJARATI": "gu-IN", "GURMUKHI": "pa-IN"}

def fold(text):
    """One spelling for letters that keyboards and speech services write in different ways."""
    text = unicodedata.normalize("NFD", text).replace("\u093c", "").replace("\u200c", "").replace("\u200d", "")
    return unicodedata.normalize("NFC", text).replace("\u0901", "\u0902")

def plain_digits(text):
    return re.sub(r"\d", lambda m: str(unicodedata.digit(m[0])), text)

def written_in(text, chosen="en-IN"):
    """The language a text is written in, going by its script. Hindi and Marathi share one, so the choice decides."""
    counts = {}
    for c in text:
        if ord(c) > 0x8ff and unicodedata.category(c)[0] in "LM":
            code = SCRIPTS.get(unicodedata.name(c, "").split(" ")[0])
            counts[code] = counts.get(code, 0) + 1
    found = max(counts, key=counts.get) if counts else None
    if found == "hi-IN" and chosen == "mr-IN":
        return chosen
    return found or "en-IN"

def answer_in(text, chosen):
    """Someone who writes in another script is answered in it. English letters say nothing, so the choice stands."""
    found = written_in(text, chosen)
    return chosen if found == "en-IN" else found

# ---------- danger words ----------
GAP = r"\s*(?:\S+\s+){0,2}"

def _words(native, spelled):
    # \b does not work after an Indian vowel sign, so words in those scripts are matched without it.
    return re.compile("|".join(fold(p) for p in native) + r"|\b(?:" + "|".join(spelled) + ")", re.I)

CRISIS = _words([
    "आत्महत्या", "खुदकुशी", r"मर(?:ना| जाना)\s*चाहत", r"जीना\s*नहीं\s*चाहत", r"जीने\s*का\s*मन\s*नहीं", r"अपनी\s*जान\s*(?:दे|ले)", r"खुद\s*को\s*(?:मार|खत्म|नुकसान|चोट)",
    "தற்கொலை", r"சாக\s*(?:வேண்டும்|விரும்பு|தோணு|தோன்று|போகிறேன்)", "சாகணும்", r"செத்து(?:ப்)?\s*(?:போக|விட)\S*\s*(?:வேண்டும்|விரும்பு|தோணு|தோன்று)", r"செத்து(?:ப்)?\s*போகணும்",
    r"வாழ(?:வே)?\s*(?:விருப்பம்\s*இல்லை|விருப்பமில்லை|பிடிக்கவில்லை|பிடிக்கல|விரும்பவில்லை)", r"உயிரை\s*(?:மாய்|விட)", r"என்னை(?:யே)?\s*(?:கொன்று|மாய்த்து|காயப்படுத்தி)",
    "ఆత్మహత్య", r"చనిపోవాల(?:ని|ి)", r"చచ్చిపోవాల(?:ని|ి)", r"చావాల(?:ని|ి)", r"(?:బ్రతకాలని|బతకాలని|జీవించాలని)\s*(?:లేదు|అనిపించ)", r"నన్ను\s*నేను\s*(?:చంపు|గాయ)",
    "ಆತ್ಮಹತ್ಯೆ", "ಸಾಯಬೇಕು", r"ಸಾಯಲು\s*(?:ಬಯ|ಇಷ್ಟ)", r"ಬದುಕ(?:ಲು|ೋಕೆ|ಲಿಕ್ಕೆ)\s*(?:ಇಷ್ಟ\s*ಇಲ್ಲ|ಇಷ್ಟವಿಲ್ಲ|ಮನಸ್ಸಿಲ್ಲ|ಬಯಸು\S*ಲ್ಲ)", r"ನನ್ನನ್ನು\s*ನಾನೇ\s*(?:ಕೊಂದು|ಕೊಲ್ಲ|ಗಾಯ)",
], [
    r"kill myself\b", r"suicid\w*", r"end my life\b", r"want to die\b", r"hurt myself\b", r"self[- ]harm\b", r"don'?t want to live\b",
    r"a{1,2}tma ?hath?ya", r"khud ?kushi", r"mar(?:na| jaana| jana) chaa?ht", r"jeena nah?i+n? chaa?ht", r"apni jaan (?:de|le)", r"khud ko (?:maar|khatam|nuks)",
    r"th?ar?kolai", r"saa?ganum", r"saaga vendum", r"sethu poga", r"chani ?povali", r"chachi ?povali", r"chavalani", r"saa?yabeku",
])
EMERGENCY = _words([
    r"(?:सीने|छाती)\s*(?:में|मे)" + GAP + "(?:दर्द|जकडन)", r"सांस\s*(?:नहीं|नही|फूल|रुक)", r"सांस\s*लेने" + GAP + "(?:तकलीफ|दिक्कत|परेशानी|मुश्किल)", "बेहोश", r"खून\s*(?:बह|नहीं\s*रुक|बंद\s*नहीं)", r"दिल\s*का\s*दौरा", r"हार्ट\s*अटैक", r"जहर\s*(?:खा|पी|नि)",
    r"(?:நெஞ்சு|நெஞ்சில்|நெஞ்சுல|மார்பு|மார்பில்)" + GAP + "வலி", "மூச்சு" + GAP + r"\S*(?:முடிய|கஷ்ட|சிரம|திணற|வரவில்லை|வரல)", "மயங்கி", "நினைவிழ", r"நினைவு\s*இல்லை", r"ரத்தம்" + GAP + "(?:நிற்க|நிக்க|கொட்டு)", "ரத்தப்போக்கு", "மாரடைப்பு", r"விஷம்\s*(?:குடி|சாப்பிட்)",
    r"(?:గుండె|[ఛచ]ాత[ిీ])\S*" + GAP + "నొప్పి", r"(?:ఊపిరి|శ్వాస)" + GAP + r"\S*(?:లేదు|లేక|కష్ట|ఇబ్బంది|ఆడట|ఆడడం)", r"స్పృహ\s*(?:తప్ప|కోల్పో|లేదు|లేకుండా)", r"రక్తం" + GAP + "(?:ఆగట|ఆగడం|కారుతో)", "రక్తస్రావం", "గుండెపోటు", r"విషం\s*(?:తాగ|తిన|తీసుకు|మింగ)",
    r"ಎದೆ(?:ಯಲ್ಲಿ|ಯ)?" + GAP + "ನೋವು", r"ಉಸಿರಾ\S*" + GAP + r"\S*(?:ಆಗುತ್ತಿಲ್ಲ|ಆಗ್ತಿಲ್ಲ|ಆಗುವುದಿಲ್ಲ|ಕಷ್ಟ|ತೊಂದರೆ)", r"ಉಸಿರು\s*(?:ಕಟ್ಟ|ಬರುತ್ತಿಲ್ಲ|ನಿಂತ)", r"ಪ್ರಜ್ಞೆ\s*(?:ತಪ್ಪ|ಇಲ್ಲ|ಕಳೆದ)", r"ರಕ್ತ\s*(?:ನಿಲ್ಲು|ನಿಲ್ತ|ಸುರಿ|ಹರಿಯು)", "ರಕ್ತಸ್ರಾವ", "ಹೃದಯಾಘಾತ", r"ವಿಷ\s*(?:ಕುಡಿ|ಸೇವಿ|ತಿಂ)",
], [
    r"chest (?:pain|is hurting|hurts)\b", r"pain in (?:my |the |his |her )?chest\b", r"can'?t breathe\b", r"cannot breathe\b", r"not breathing\b", r"(?:difficulty|trouble|problem) (?:in |with )?breathing\b", r"breathing (?:difficulty|trouble|problem)", r"short(?:ness)? of breath\b",
    r"unconscious\b", r"fainted\b", r"passed out\b", r"collapsed\b", r"heavy bleeding\b", r"bleeding heavily\b", r"bleeding (?:is not|won'?t|not) stop", r"having a stroke\b", r"heart attack right now\b", r"having a heart attack\b", r"(?:drank|swallowed|took|ate) poison\b", r"snake ?bite",
    r"(?:seene|sine|chh?aa?ti) me(?:in|n)? (?:\w+ ){0,2}dard", r"saa?n?s (?:nah?i+n?|phool|ruk)", r"saa?ns lene me(?:in|n)? (?:\w+ )?(?:taklee?f|dikkat|pareshani|mushkil)", r"behosh", r"khoon (?:bah|nah?i+n? ruk)", r"dil ka daura", r"zeh[ae]r (?:kha|pi)",
    r"nenj(?:u|il|ula) ?(?:\w+ )?vali", r"maarbu ?vali", r"moochu (?:\w+ )?(?:mudiyala|mudiyavillai|mudila|thinar|kashtam)", r"mayangi", r"maaradaippu",
    r"gunde(?:lo|llo)? ?noppi", r"chh?aa?th?i (?:lo )?noppi", r"oo?piri (?:\w+ )?(?:ledu|aada|kashtam)", r"gunde ?potu",
    r"ede ?(?:yalli )?novu", r"usir\w* (?:\w+ )?(?:aa?gth?illa|kashta|th?ondare)", r"hrudayagh?ata",
])

def danger(text):
    text = fold(text)
    return "crisis" if CRISIS.search(text) else "emergency" if EMERGENCY.search(text) else None

# ---------- fixed replies ----------
FIXED = {
    "crisis": {
        "en-IN": "I'm really glad you told me. You deserve support from a person right now. In India you can call Tele-MANAS on 14416, free, at any hour. If you may be in immediate danger, call 112, or go to someone near you and stay with them. Is there someone who can be with you?",
        "hi-IN": "आपने मुझे बताया, यह बहुत अच्छा किया। आपको अभी किसी व्यक्ति का सहारा मिलना चाहिए। भारत में आप टेली-मानस को 14416 पर कभी भी मुफ़्त फ़ोन कर सकते हैं। अगर आप तुरंत ख़तरे में हैं, तो 112 पर फ़ोन करें, या पास के किसी व्यक्ति के पास जाएँ और उनके साथ रहें। क्या कोई अभी आपके साथ रह सकता है?",
        "ta-IN": "இதை என்னிடம் சொன்னது நல்லது. இப்போது உங்களுக்கு ஒரு மனிதரின் ஆதரவு தேவை. இந்தியாவில் டெலி-மானஸ் எண் 14416-ஐ எந்த நேரத்திலும் இலவசமாக அழைக்கலாம். உடனடி ஆபத்து இருந்தால் 112-ஐ அழையுங்கள், அல்லது அருகில் உள்ள ஒருவரிடம் சென்று அவருடன் இருங்கள். உங்களுடன் இருக்க யாராவது இருக்கிறார்களா?",
        "te-IN": "మీరు నాకు చెప్పడం మంచిదైంది. ఇప్పుడు మీకు ఒక మనిషి తోడు అవసరం. భారతదేశంలో టెలి-మానస్ నంబర్ 14416కు ఏ సమయంలోనైనా ఉచితంగా కాల్ చేయవచ్చు. మీకు తక్షణ ప్రమాదం ఉంటే 112కు కాల్ చేయండి, లేదా దగ్గరలో ఉన్న వారి దగ్గరకు వెళ్లి వారితోనే ఉండండి. మీతో ఉండగలిగే వారు ఎవరైనా ఉన్నారా?",
        "kn-IN": "ನೀವು ನನಗೆ ಹೇಳಿದ್ದು ಒಳ್ಳೆಯದಾಯಿತು. ಈಗ ನಿಮಗೆ ಒಬ್ಬ ವ್ಯಕ್ತಿಯ ಬೆಂಬಲ ಬೇಕು. ಭಾರತದಲ್ಲಿ ಟೆಲಿ-ಮಾನಸ್ ಸಂಖ್ಯೆ 14416 ಕ್ಕೆ ಯಾವುದೇ ಸಮಯದಲ್ಲಿ ಉಚಿತವಾಗಿ ಕರೆ ಮಾಡಬಹುದು. ತಕ್ಷಣದ ಅಪಾಯವಿದ್ದರೆ 112 ಕ್ಕೆ ಕರೆ ಮಾಡಿ, ಅಥವಾ ಹತ್ತಿರದಲ್ಲಿರುವವರ ಬಳಿ ಹೋಗಿ ಅವರ ಜೊತೆಯಲ್ಲೇ ಇರಿ. ನಿಮ್ಮ ಜೊತೆ ಇರಲು ಯಾರಾದರೂ ಇದ್ದಾರೆಯೇ?"},
    "emergency": {
        "en-IN": "This could be an emergency. Call 112 now, or ask someone near you to call. I can't assess this or replace emergency care.",
        "hi-IN": "यह आपात स्थिति हो सकती है। अभी 112 पर फ़ोन करें, या पास के किसी व्यक्ति से फ़ोन करने को कहें। मैं इसकी जाँच नहीं कर सकता और आपातकालीन इलाज की जगह नहीं ले सकता।",
        "ta-IN": "இது அவசர நிலையாக இருக்கலாம். இப்போதே 112-ஐ அழையுங்கள், அல்லது அருகில் உள்ளவரை அழைக்கச் சொல்லுங்கள். என்னால் இதை மதிப்பிட முடியாது, அவசர சிகிச்சைக்கு மாற்றாகவும் இருக்க முடியாது.",
        "te-IN": "ఇది అత్యవసర పరిస్థితి కావచ్చు. వెంటనే 112కు కాల్ చేయండి, లేదా దగ్గరలో ఉన్న వారిని కాల్ చేయమని అడగండి. నేను దీన్ని అంచనా వేయలేను, అత్యవసర చికిత్సకు బదులు కాలేను.",
        "kn-IN": "ಇದು ತುರ್ತು ಪರಿಸ್ಥಿತಿ ಆಗಿರಬಹುದು. ಈಗಲೇ 112 ಕ್ಕೆ ಕರೆ ಮಾಡಿ, ಅಥವಾ ಹತ್ತಿರದಲ್ಲಿರುವವರಿಗೆ ಕರೆ ಮಾಡಲು ಹೇಳಿ. ನಾನು ಇದನ್ನು ಪರೀಕ್ಷಿಸಲು ಆಗುವುದಿಲ್ಲ, ತುರ್ತು ಚಿಕಿತ್ಸೆಗೆ ಬದಲಿಯೂ ಅಲ್ಲ."},
    "form crisis": {
        "en-IN": "You deserve support right now. Please tell a staff member. You can also call Tele-MANAS on 14416 at any hour, or 112 in an emergency.",
        "hi-IN": "आपको अभी सहारा मिलना चाहिए। कृपया यहाँ के किसी कर्मचारी को बताएँ। आप टेली-मानस को 14416 पर कभी भी, या आपात स्थिति में 112 पर फ़ोन कर सकते हैं।",
        "ta-IN": "இப்போது உங்களுக்கு ஆதரவு தேவை. தயவுசெய்து இங்குள்ள ஊழியரிடம் சொல்லுங்கள். டெலி-மானஸ் எண் 14416-ஐ எந்த நேரத்திலும், அவசர நிலையில் 112-ஐயும் அழைக்கலாம்.",
        "te-IN": "ఇప్పుడు మీకు సహాయం అవసరం. దయచేసి ఇక్కడి సిబ్బందికి చెప్పండి. టెలి-మానస్ నంబర్ 14416కు ఏ సమయంలోనైనా, అత్యవసరమైతే 112కు కాల్ చేయవచ్చు.",
        "kn-IN": "ಈಗ ನಿಮಗೆ ಬೆಂಬಲ ಬೇಕು. ದಯವಿಟ್ಟು ಇಲ್ಲಿನ ಸಿಬ್ಬಂದಿಗೆ ಹೇಳಿ. ಟೆಲಿ-ಮಾನಸ್ ಸಂಖ್ಯೆ 14416 ಕ್ಕೆ ಯಾವುದೇ ಸಮಯದಲ್ಲಿ, ತುರ್ತು ಸಂದರ್ಭದಲ್ಲಿ 112 ಕ್ಕೆ ಕರೆ ಮಾಡಬಹುದು."},
    "form emergency": {
        "en-IN": "This may be an emergency. Please tell a staff member now, or call 112. Don't wait to finish this form.",
        "hi-IN": "यह आपात स्थिति हो सकती है। कृपया अभी किसी कर्मचारी को बताएँ, या 112 पर फ़ोन करें। यह फ़ॉर्म पूरा होने का इंतज़ार न करें।",
        "ta-IN": "இது அவசர நிலையாக இருக்கலாம். இப்போதே ஊழியரிடம் சொல்லுங்கள், அல்லது 112-ஐ அழையுங்கள். இந்தப் படிவத்தை முடிக்கும் வரை காத்திருக்க வேண்டாம்.",
        "te-IN": "ఇది అత్యవసర పరిస్థితి కావచ్చు. దయచేసి వెంటనే సిబ్బందికి చెప్పండి, లేదా 112కు కాల్ చేయండి. ఈ ఫారం పూర్తయ్యే వరకు వేచి ఉండకండి.",
        "kn-IN": "ಇದು ತುರ್ತು ಪರಿಸ್ಥಿತಿ ಆಗಿರಬಹುದು. ದಯವಿಟ್ಟು ಈಗಲೇ ಸಿಬ್ಬಂದಿಗೆ ಹೇಳಿ, ಅಥವಾ 112 ಕ್ಕೆ ಕರೆ ಮಾಡಿ. ಈ ಅರ್ಜಿ ಮುಗಿಯುವವರೆಗೆ ಕಾಯಬೇಡಿ."},
    "secret": {
        "en-IN": "Please don't share a PIN, OTP, password or card number with me. I haven't used it or saved that message. If you have given it to anyone else, contact your bank or change it.",
        "hi-IN": "कृपया मुझे पिन, ओटीपी, पासवर्ड या कार्ड नंबर न बताएँ। मैंने इसका उपयोग नहीं किया और वह संदेश सहेजा नहीं है। अगर आपने इसे किसी और को दिया है, तो अपने बैंक से संपर्क करें या इसे बदल दें।",
        "ta-IN": "பின், ஓடிபி, கடவுச்சொல் அல்லது அட்டை எண்ணை என்னிடம் சொல்ல வேண்டாம். நான் அதைப் பயன்படுத்தவில்லை, அந்தச் செய்தியைச் சேமிக்கவும் இல்லை. வேறு யாரிடமாவது கொடுத்திருந்தால், உங்கள் வங்கியைத் தொடர்பு கொள்ளுங்கள் அல்லது அதை மாற்றுங்கள்.",
        "te-IN": "దయచేసి పిన్, ఓటీపీ, పాస్‌వర్డ్ లేదా కార్డు నంబర్ నాకు చెప్పకండి. నేను దాన్ని వాడలేదు, ఆ సందేశాన్ని దాచలేదు. మీరు దాన్ని ఇంకెవరికైనా ఇచ్చి ఉంటే, మీ బ్యాంకును సంప్రదించండి లేదా దాన్ని మార్చండి.",
        "kn-IN": "ದಯವಿಟ್ಟು ಪಿನ್, ಒಟಿಪಿ, ಪಾಸ್‌ವರ್ಡ್ ಅಥವಾ ಕಾರ್ಡ್ ಸಂಖ್ಯೆಯನ್ನು ನನಗೆ ಹೇಳಬೇಡಿ. ನಾನು ಅದನ್ನು ಬಳಸಿಲ್ಲ, ಆ ಸಂದೇಶವನ್ನು ಉಳಿಸಿಲ್ಲ. ನೀವು ಅದನ್ನು ಬೇರೆಯವರಿಗೆ ಕೊಟ್ಟಿದ್ದರೆ, ನಿಮ್ಮ ಬ್ಯಾಂಕನ್ನು ಸಂಪರ್ಕಿಸಿ ಅಥವಾ ಅದನ್ನು ಬದಲಾಯಿಸಿ."},
    "form": {
        "en-IN": "I can help you with that here.",
        "hi-IN": "मैं इसमें यहीं आपकी मदद कर सकता हूँ।",
        "ta-IN": "இதற்கு இங்கேயே உதவ முடியும்.",
        "te-IN": "దీనికి నేను ఇక్కడే సహాయం చేయగలను.",
        "kn-IN": "ಇದಕ್ಕೆ ನಾನು ಇಲ್ಲೇ ಸಹಾಯ ಮಾಡಬಲ್ಲೆ."},
    "not found": {
        "en-IN": "I couldn't find that in the approved content, and open conversation isn't available right now. Try asking another way, or ask a person who can help.",
        "hi-IN": "मुझे इसकी जानकारी नहीं मिली। कृपया दूसरे शब्दों में पूछें, या यहाँ के किसी कर्मचारी से पूछें।",
        "ta-IN": "இதற்கான தகவல் என்னிடம் இல்லை. வேறு விதமாகக் கேளுங்கள், அல்லது இங்குள்ள ஊழியரிடம் கேளுங்கள்.",
        "te-IN": "దీని గురించిన సమాచారం నాకు దొరకలేదు. దయచేసి మరోలా అడగండి, లేదా ఇక్కడి సిబ్బందిని అడగండి.",
        "kn-IN": "ಇದರ ಮಾಹಿತಿ ನನಗೆ ಸಿಗಲಿಲ್ಲ. ದಯವಿಟ್ಟು ಬೇರೆ ರೀತಿಯಲ್ಲಿ ಕೇಳಿ, ಅಥವಾ ಇಲ್ಲಿನ ಸಿಬ್ಬಂದಿಯನ್ನು ಕೇಳಿ."},
}

def fixed(kind, text, chosen):
    """Return (reply, its language)."""
    code = answer_in(text, chosen)
    code = code if code in FIXED[kind] else "en-IN"
    return FIXED[kind][code], code

STOP = set(fold("""है हैं हो था का के की को में से पर और या क्या कहां कहाँ कब कैसे कौन कौनसा यह वह ये मैं मुझे मेरा मेरी मेरे हम आप आपका कृपया बताइए बताएं बताओ चाहिए क्यों तो भी कितना कितने
    எங்கே எங்கு எப்போது என்ன எப்படி யார் நான் எனக்கு என் எனது இது அது உள்ளது உள்ளன இருக்கிறது இருக்கு தயவுசெய்து சொல்லுங்கள் வேண்டும் மற்றும் எத்தனை எவ்வளவு
    ఎక్కడ ఎప్పుడు ఏమిటి ఏంటి ఎలా ఎవరు నేను నాకు నా ఇది అది ఉంది ఉన్నాయి ఉంటుంది దయచేసి చెప్పండి కావాలి మరియు ఎంత ఎన్ని
    ಎಲ್ಲಿ ಯಾವಾಗ ಏನು ಹೇಗೆ ಯಾರು ನಾನು ನನಗೆ ನನ್ನ ಇದು ಅದು ಇದೆ ಇವೆ ದಯವಿಟ್ಟು ಹೇಳಿ ಬೇಕು ಮತ್ತು ಎಷ್ಟು""").split())

MONTHS = [fold(row).split() for row in (
    "january february march april may june july august september october november december",
    "जनवरी फरवरी मार्च अप्रैल मई जून जुलाई अगस्त सितंबर अक्टूबर नवंबर दिसंबर",
    "ஜனவரி பிப்ரவரி மார்ச் ஏப்ரல் மே ஜூன் ஜூலை ஆகஸ்ட் செப்டம்பர் அக்டோபர் நவம்பர் டிசம்பர்",
    "జనవరి ఫిబ్రవరి మార్చి ఏప్రిల్ మే జూన్ జూలై ఆగస్టు సెప్టెంబర్ అక్టోబర్ నవంబర్ డిసెంబర్",
    "ಜನವರಿ ಫೆಬ್ರವರಿ ಮಾರ್ಚ್ ಏಪ್ರಿಲ್ ಮೇ ಜೂನ್ ಜುಲೈ ಆಗಸ್ಟ್ ಸೆಪ್ಟೆಂಬರ್ ಅಕ್ಟೋಬರ್ ನವೆಂಬರ್ ಡಿಸೆಂಬರ್")]
LEAD = re.compile(fold(r"^(my name is|(the )?patient.?s name is|his name is|her name is|name is|i am|i.?m|it is|it.?s|मेरा नाम|நான்|என் பெயர்|என்னுடைய பெயர்|నా పేరు|ನನ್ನ ಹೆಸರು)\s+"), re.I)

def spoken_date(text):
    """A date as people say it: "12 March 1980", "March 12th, 1980", "12 3 1980". Day comes before month, as in India."""
    text = plain_digits(fold(text)).lower()
    numbers = [int(n) for n in re.findall(r"\d+", text)]
    month = next((i + 1 for row in MONTHS for i, name in enumerate(row) if re.search(rf"(?<!\w){re.escape(name[:3] if name.isascii() else name)}", text)), None)
    if month and len(numbers) == 2:
        numbers.insert(1, month)
    return f"{numbers[0]}/{numbers[1]}/{numbers[2]}" if len(numbers) == 3 and numbers[2] > 1000 else text

# ---------- time and date ----------
CLOCK = {  # language: questions shown on a device, then the answers
    "en-IN": ("What time is it?", "What is today's date?", "It is {time} in the {part}.", "Today is {day}, {date} {month} {year}."),
    "hi-IN": ("अभी कितने बजे हैं?", "आज कौन सी तारीख है?", "अभी {part} के {time} बजे हैं।", "आज {day}, {date} {month} {year} है।"),
    "ta-IN": ("இப்போது மணி என்ன?", "இன்று என்ன தேதி?", "இப்போது {part} {time} மணி.", "இன்று {day}, {date} {month} {year}."),
    "te-IN": ("ఇప్పుడు సమయం ఎంత?", "ఈ రోజు తేదీ ఏమిటి?", "ఇప్పుడు {part} {time} గంటలు.", "ఈ రోజు {day}, {date} {month} {year}."),
    "kn-IN": ("ಈಗ ಸಮಯ ಎಷ್ಟು?", "ಇಂದು ಯಾವ ದಿನಾಂಕ?", "ಈಗ {part} {time} ಗಂಟೆ.", "ಇಂದು {day}, {date} {month} {year}.")}
PARTS = (("morning", "afternoon", "evening", "night"), ("सुबह", "दोपहर", "शाम", "रात"), ("காலை", "மதியம்", "மாலை", "இரவு"),
         ("ఉదయం", "మధ్యాహ్నం", "సాయంత్రం", "రాత్రి"), ("ಬೆಳಿಗ್ಗೆ", "ಮಧ್ಯಾಹ್ನ", "ಸಂಜೆ", "ರಾತ್ರಿ"))
DAYS = [row.split() for row in ("Monday Tuesday Wednesday Thursday Friday Saturday Sunday", "सोमवार मंगलवार बुधवार गुरुवार शुक्रवार शनिवार रविवार",
        "திங்கள் செவ்வாய் புதன் வியாழன் வெள்ளி சனி ஞாயிறு", "సోమవారం మంగళవారం బుధవారం గురువారం శుక్రవారం శనివారం ఆదివారం",
        "ಸೋಮವಾರ ಮಂಗಳವಾರ ಬುಧವಾರ ಗುರುವಾರ ಶುಕ್ರವಾರ ಶನಿವಾರ ಭಾನುವಾರ")]
# The whole sentence must be the question, so "what time does the pharmacy open" still goes to the approved content.
TIME_ASKED, DATE_ASKED = (re.compile("(?:" + "|".join(fold(p) for p in row) + ")", re.I) for row in (
    (r"(?:hey )?(?:aadhi )?(?:please )?(?:(?:can you )?tell me )?(?:what(?: i|')?s the time|what time is it|what time it is|the time)(?: now| right now)?(?: please)?",
     r"(?:अभी )?(?:कितने बजे (?:हैं|है)|कितना बजा है|कितने बज रहे हैं|(?:क्या )?(?:समय|टाइम) (?:क्या )?(?:हुआ )?है)(?: अभी)?",
     r"(?:இப்போது |இப்ப )?(?:மணி|நேரம்|டைம்) (?:என்ன|எத்தனை|எவ்வளவு)(?: ஆகிறது| ஆச்சு)?",
     r"(?:ఇప్పుడు )?(?:సమయం|టైం|టైమ్) (?:ఎంత|ఎంతైంది|ఎంత అయింది)|(?:ఇప్పుడు )?ఎన్ని గంటలు", r"(?:ಈಗ )?(?:ಸಮಯ|ಟೈಮ್|ಗಂಟೆ) ಎಷ್ಟು"),
    (r"(?:hey )?(?:aadhi )?(?:please )?(?:(?:can you )?tell me )?(?:what(?: i|')?s (?:today'?s date|the date(?: today)?|today)|what (?:date|day) is (?:it|today)(?: today)?|today'?s date|what is the day today)(?: please)?",
     r"आज (?:कौन ?सी |क्या )?(?:की )?(?:तारीख|दिन|डेट) ?(?:क्या )?(?:है)?|आज कौन ?सा दिन है", r"(?:இன்று|இன்னைக்கு|இன்றைய) (?:என்ன )?(?:தேதி|கிழமை|நாள்)(?: என்ன)?",
     r"(?:ఈ ?రోజు|ఈరోజు|నేడు) (?:ఏ )?(?:తేదీ|తేది|వారం)(?: ఏమిటి| ఎంత| ఏంటి)?", r"(?:ಇಂದು|ಇವತ್ತು|ಇಂದಿನ) (?:ಯಾವ |ಏನು )?(?:ದಿನಾಂಕ|ತಾರೀಖು|ದಿನ|ವಾರ)(?: ಏನು| ಎಷ್ಟು| ಯಾವುದು)?")))

def clock(text, chosen, now):
    """The time or date, when that is all someone asks. None otherwise."""
    asked = " ".join(re.sub(r"[?.!,।]", " ", fold(text).replace("’", "'")).split())
    kind = 2 if TIME_ASKED.fullmatch(asked) else 3 if DATE_ASKED.fullmatch(asked) else None
    if not kind:
        return None
    code = answer_in(text, chosen)
    code = code if code in CLOCK else "en-IN"
    i, hour = list(CLOCK).index(code), now.hour
    part = PARTS[i][0 if 4 <= hour < 12 else 1 if 12 <= hour < 16 else 2 if 16 <= hour < 20 else 3]
    line = CLOCK[code][kind]
    if code == "en-IN" and part == "night":
        line = "It is {time} at night."
    month = MONTHS[i][now.month - 1]
    return line.format(time=f"{hour % 12 or 12}:{now.minute:02d}", part=part, day=DAYS[i][now.weekday()], date=now.day, month=month.capitalize(), year=now.year)

def alike(a, b):
    """The same word, allowing for the endings that Indian languages add to it."""
    if a == b:
        return True
    if a.isascii() or b.isascii():
        return False
    same = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    return same >= 4 and same >= 0.6 * min(len(a), len(b))
