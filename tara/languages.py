"""Offline language choices and enrollment text for local voice profiles."""

from __future__ import annotations

import re


LANGUAGES = {
    "en": {"name": "English", "locale": "en-IN", "tts": "en_IN", "aliases": ["english", "अंग्रेज़ी", "angrezi"], "paragraph": "On a quiet morning, I like to notice the small details around me: warm sunlight, a cup of tea, and the sounds of the neighborhood waking up. I can speak clearly, pause between thoughts, and change my pace when a sentence becomes longer. This short reading helps Tara learn the sound of my voice in English."},
    "hi": {"name": "Hindi", "locale": "hi-IN", "tts": "hi_IN", "aliases": ["hindi", "हिंदी", "हिन्दी", "hindī"], "paragraph": "आज सुबह मौसम सुहावना है। खिड़की के पास बैठकर चाय पीना अच्छा लगता है। बाहर पेड़ों पर बैठे पक्षियों की आवाज़ सुनाई दे रही है। दिन की शुरुआत शांति से करना अच्छा है। हर शब्द को साफ़ और स्वाभाविक गति से बोलना ज़रूरी है। यह अनुच्छेद तारा को मेरी हिंदी आवाज़ पहचानने में मदद करेगा।"},
    "bn": {"name": "Bengali", "locale": "bn-IN", "tts": "bn_IN", "aliases": ["bengali", "bangla", "বাংলা", "বাঙালি"], "paragraph": "আজ সকালে আকাশ পরিষ্কার, আর জানালার পাশে বসে আমি এক কাপ চা খাচ্ছি। দূরে পাখির ডাক শোনা যাচ্ছে, রাস্তায় ধীরে ধীরে মানুষের চলাচল বাড়ছে। শান্তভাবে কথা বললে প্রতিটি শব্দ স্পষ্ট হয়। এই ছোট অনুচ্ছেদটি আমি স্বাভাবিক গতিতে পড়ছি, যাতে তারা আমার কণ্ঠস্বর চিনতে পারে।"},
    "te": {"name": "Telugu", "locale": "te-IN", "tts": "te_IN", "aliases": ["telugu", "తెలుగు"], "paragraph": "ఈ ఉదయం ఆకాశం నిర్మలంగా ఉంది. కిటికీ పక్కన కూర్చొని ఒక కప్పు టీ తాగుతూ, బయట చెట్లపై పక్షుల కిలకిలారావాలు వింటున్నాను. రోజును ప్రశాంతంగా ప్రారంభించడం నాకు ఇష్టం. ప్రతి మాటను స్పష్టంగా, సహజమైన వేగంతో చెబుతాను. ఈ చిన్న పేరా ద్వారా తార నా స్వరాన్ని గుర్తించగలదు."},
    "mr": {"name": "Marathi", "locale": "mr-IN", "tts": "mr_IN", "aliases": ["marathi", "मराठी"], "paragraph": "आज सकाळी हवामान छान आहे. खिडकीजवळ बसून चहा घेताना बाहेरच्या झाडांवरचे पक्षी ऐकू येतात. दिवसाची सुरुवात शांतपणे करायला मला आवडते. मी प्रत्येक शब्द स्पष्ट आणि नैसर्गिक गतीने बोलेन. हा छोटा परिच्छेद वाचल्यामुळे ताराला मराठीतील माझा आवाज ओळखता येईल."},
    "ta": {"name": "Tamil", "locale": "ta-IN", "tts": "ta_IN", "aliases": ["tamil", "தமிழ்", "தமிழ் மொழி"], "paragraph": "இன்று காலை வானம் தெளிவாக இருக்கிறது. ஜன்னல் அருகில் அமர்ந்து தேநீர் குடிக்கும்போது, மரங்களில் அமர்ந்திருக்கும் பறவைகளின் குரலைக் கேட்கிறேன். நாளை அமைதியாகத் தொடங்குவது எனக்கு பிடிக்கும். ஒவ்வொரு சொல்லையும் இயல்பான வேகத்தில் தெளிவாகப் பேசுவேன். இந்தச் சிறிய பகுதி மூலம் தாரா என் குரலை அறிந்துகொள்ள முடியும்."},
    "gu": {"name": "Gujarati", "locale": "gu-IN", "tts": "gu_IN", "aliases": ["gujarati", "ગુજરાતી"], "paragraph": "આજે સવારનું આકાશ સ્વચ્છ છે. બારી પાસે ચાનો કપ છે અને બહારનાં ઝાડ પર બેઠેલા પક્ષીઓનો અવાજ સંભળાય છે. દિવસની શરૂઆત શાંતિથી કરવી સારી લાગે છે. દરેક શબ્દ સ્પષ્ટ અને સ્વાભાવિક ગતિએ બોલવો જરૂરી છે. આ નાનો ફકરો વાંચવાથી તારા મારો ગુજરાતી અવાજ ઓળખી શકશે."},
    "kn": {"name": "Kannada", "locale": "kn-IN", "tts": "kn_IN", "aliases": ["kannada", "ಕನ್ನಡ"], "paragraph": "ಇಂದು ಬೆಳಿಗ್ಗೆ ಆಕಾಶ ಸ್ವಚ್ಛವಾಗಿದೆ. ಕಿಟಕಿಯ ಬಳಿ ಕುಳಿತು ಚಹಾ ಕುಡಿಯುತ್ತಾ, ಹೊರಗಿನ ಮರಗಳ ಮೇಲೆ ಕುಳಿತಿರುವ ಹಕ್ಕಿಗಳ ಧ್ವನಿಯನ್ನು ಕೇಳುತ್ತಿದ್ದೇನೆ. ದಿನವನ್ನು ಶಾಂತವಾಗಿ ಆರಂಭಿಸುವುದು ನನಗೆ ಇಷ್ಟ. ಪ್ರತಿಯೊಂದು ಪದವನ್ನೂ ಸಹಜ ವೇಗದಲ್ಲಿ ಸ್ಪಷ್ಟವಾಗಿ ಹೇಳುತ್ತೇನೆ. ಈ ಚಿಕ್ಕ ಪ್ಯಾರಾಗ್ರಾಫ್‌ನಿಂದ ತಾರಾ ನನ್ನ ಕನ್ನಡ ಧ್ವನಿಯನ್ನು ಗುರುತಿಸಬಹುದು."},
    "ml": {"name": "Malayalam", "locale": "ml-IN", "tts": "ml_IN", "aliases": ["malayalam", "മലയാളം"], "paragraph": "ഇന്ന് രാവിലെ ആകാശം തെളിഞ്ഞിരിക്കുന്നു. ജനലിനരികിൽ ഇരുന്ന് ചായ കുടിക്കുമ്പോൾ പുറത്തുള്ള മരങ്ങളിൽ പക്ഷികളുടെ ശബ്ദം കേൾക്കാം. ദിവസം ശാന്തമായി തുടങ്ങുന്നത് എനിക്ക് ഇഷ്ടമാണ്. ഓരോ വാക്കും സ്വാഭാവികമായ വേഗത്തിൽ വ്യക്തമായി പറയാം. ഈ ചെറിയ ഖണ്ഡികയിലൂടെ താരയ്ക്ക് എന്റെ മലയാള ശബ്ദം തിരിച്ചറിയാൻ കഴിയും."},
    "pa": {"name": "Punjabi", "locale": "pa-IN", "tts": "pa_IN", "aliases": ["punjabi", "ਪੰਜਾਬੀ", "ਪੰਜਾਬੀ ਭਾਸ਼ਾ"], "paragraph": "ਅੱਜ ਸਵੇਰ ਦਾ ਮੌਸਮ ਬਹੁਤ ਸੋਹਣਾ ਹੈ। ਖਿੜਕੀ ਕੋਲ ਚਾਹ ਦਾ ਕੱਪ ਹੈ ਅਤੇ ਬਾਹਰ ਦਰੱਖਤਾਂ ਉੱਤੇ ਬੈਠੇ ਪੰਛੀਆਂ ਦੀਆਂ ਆਵਾਜ਼ਾਂ ਸੁਣਾਈ ਦੇ ਰਹੀਆਂ ਹਨ। ਦਿਨ ਦੀ ਸ਼ੁਰੂਆਤ ਸ਼ਾਂਤੀ ਨਾਲ ਕਰਨੀ ਚੰਗੀ ਲੱਗਦੀ ਹੈ। ਹਰ ਸ਼ਬਦ ਸਾਫ਼ ਤੇ ਕੁਦਰਤੀ ਰਫ਼ਤਾਰ ਨਾਲ ਬੋਲਣਾ ਜ਼ਰੂਰੀ ਹੈ, ਤਾਂ ਜੋ ਤਾਰਾ ਮੇਰੀ ਪੰਜਾਬੀ ਆਵਾਜ਼ ਪਛਾਣ ਸਕੇ।"},
    "ur": {"name": "Urdu", "locale": "ur-IN", "tts": "ur_IN", "aliases": ["urdu", "اردو"], "paragraph": "آج صبح موسم خوشگوار ہے۔ کھڑکی کے پاس چائے کا کپ رکھا ہے اور باہر درختوں پر بیٹھے پرندوں کی آوازیں سنائی دے رہی ہیں۔ دن کا آغاز سکون سے کرنا اچھا لگتا ہے۔ ہر لفظ صاف اور فطری رفتار سے بولنا ضروری ہے، تاکہ تارا اردو میں میری آواز پہچان سکے۔"},
}


VOICE_PREVIEW_PHRASES = {
    "en": ("Hello, I’m Tara. I’m here to help.", "This is {voice_title} voice."),
    "hi": ("नमस्ते, मैं तारा हूँ। मैं आपकी मदद के लिए यहाँ हूँ।", "यह {voice_title} की आवाज़ है।"),
    "bn": ("নমস্কার, আমি তারা। আমি আপনাকে সাহায্য করতে এখানে আছি।", "এটি {voice_title}-এর কণ্ঠস্বর।"),
    "te": ("నమస్కారం, నేను తారా. మీకు సహాయం చేయడానికి ఇక్కడ ఉన్నాను।", "ఇది {voice_title} స్వరం."),
    "mr": ("नमस्कार, मी तारा आहे. मी तुमच्या मदतीसाठी येथे आहे.", "तुम्ही ऐकत आहात {voice_title} यांचा आवाज."),
    "ta": ("வணக்கம், நான் தாரா. உங்களுக்கு உதவ நான் இங்கே இருக்கிறேன்.", "இது {voice_title} குரல்."),
    "gu": ("નમસ્તે, હું તારા છું. તમારી મદદ કરવા માટે અહીં છું.", "આ {voice_title}નો અવાજ છે."),
    "kn": ("ನಮಸ್ಕಾರ, ನಾನು ತಾರಾ. ನಿಮಗೆ ಸಹಾಯ ಮಾಡಲು ಇಲ್ಲಿದ್ದೇನೆ.", "ಇದು {voice_title} ಅವರ ಧ್ವನಿ."),
    "ml": ("നമസ്കാരം, ഞാൻ താരയാണ്. നിങ്ങളെ സഹായിക്കാൻ ഞാൻ ഇവിടെയുണ്ട്.", "ഇത് {voice_title}യുടെ ശബ്ദമാണ്."),
    "pa": ("ਸਤ ਸ੍ਰੀ ਅਕਾਲ, ਮੈਂ ਤਾਰਾ ਹਾਂ। ਮੈਂ ਤੁਹਾਡੀ ਮਦਦ ਲਈ ਇੱਥੇ ਹਾਂ।", "ਇਹ {voice_title} ਦੀ ਆਵਾਜ਼ ਹੈ।"),
    "ur": ("السلام علیکم، میں تارا ہوں۔ میں آپ کی مدد کے لیے حاضر ہوں۔", "یہ {voice_title} کی آواز ہے۔"),
}


def voice_preview_phrases(voice_title: str, locale: str) -> tuple[str, str]:
    """Return a localized preview greeting and its matching visible label."""
    language_code = re.split(r"[-_]", locale.strip().lower(), maxsplit=1)[0]
    greeting, label = VOICE_PREVIEW_PHRASES.get(language_code, VOICE_PREVIEW_PHRASES["en"])
    title = " ".join(voice_title.split())[:160]
    return greeting, label.format(voice_title=title)


def language(code: str) -> dict:
    try:
        return LANGUAGES[code]
    except KeyError as exc:
        raise ValueError("Choose a supported enrollment language.") from exc


def detect_language_switch(text: str, enrolled: list[str]) -> str | None:
    """Recognize explicit language-switch requests in common Indian phrasing."""
    raw = text.strip().lower()
    if not raw:
        return None
    english_intent = re.search(r"\b(switch|change|speak|talk|reply|respond|continue|use)\b", raw)
    native_intent = any(word in raw for word in (
        "bolo", "boliye", "baat karo", "baat kijiye", "jawab do", "jawab dijiye", "badlo", "badal do",
        "बोलो", "बोलिए", "बोल", "बात करो", "बात कीजिए", "जवाब दो", "जवाब दीजिए", "बदल",
        "কথা বলো", "কথা বলুন", "বলুন", "বলো", "বদলাও",
        "మాట్లాడు", "మాట్లాడండి", "మార్చు",
        "பேசு", "பேசுங்கள்", "மாற்று",
        "બોલો", "વાત કરો", "બદલો",
        "ಮಾತನಾಡು", "ಮಾತನಾಡಿ", "ಬದಲಿಸು",
        "സംസാരിക്കൂ", "പറയൂ", "മാറ്റൂ",
        "ਬੋਲੋ", "ਗੱਲ ਕਰੋ", "ਬਦਲੋ",
        "بات کریں", "بات کرو", "بولیں", "تبدیل",
    ))
    for code in enrolled:
        aliases = LANGUAGES.get(code, {}).get("aliases", [])
        if not any(alias.lower() in raw for alias in aliases):
            continue
        # Require a clear switch verb so merely mentioning a language does not
        # change the user's preference.
        if english_intent or native_intent:
            return code
    return None
