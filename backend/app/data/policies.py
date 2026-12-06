"""Demo company policies for Indore Central Distributors (sample SOPs written for this prototype).

Each policy has: an English rule (source of truth), a one-line summary in each of the five supported
languages (Hinglish, Hindi, English, Marathi, Gujarati), machine-checkable conditions, search keywords
(in the same languages), and the document + section it comes from, so answers can cite their source.
"""

from datetime import date

CASH_SOP = "Cash and Payment Handling SOP"
DAMAGE_SOP = "Damage and Returns SOP"
APP_GUIDE = "Driver App Operating Guide"

POLICIES: list[dict] = [
    {
        "code": "PAY-CHEQUE-01", "category": "payment", "title": "Accepting cheques",
        "rule_text": "Drivers may accept a cheque only from customers marked as cheque-eligible, and only up to ₹50,000 per "
                     "delivery. The driver must photograph the cheque before leaving the shop. All other customers pay by cash or UPI.",
        "summaries": {
            "hinglish": "Cheque sirf cheque-eligible shop se, ₹50,000 tak, aur cheque ki photo zaroori hai.",
            "hi-IN": "चेक सिर्फ़ चेक-योग्य दुकान से, ₹50,000 तक, और चेक की फ़ोटो ज़रूरी है।",
            "en-IN": "Cheques only from cheque-eligible shops, up to ₹50,000, with a photo of the cheque.",
            "mr-IN": "धनादेश फक्त पात्र दुकानाकडूनच, ₹50,000 पर्यंत, आणि धनादेशाचा फोटो आवश्यक.",
            "gu-IN": "ચેક ફક્ત ચેક-પાત્ર દુકાનમાંથી, ₹50,000 સુધી, અને ચેકનો ફોટો જરૂરી.",
        },
        "conditions": [
            {"type": "customer_flag", "field": "cheque_allowed", "equals": True, "message": "Customer must be cheque-eligible"},
            {"type": "max_amount", "max_paise": 50_000_00, "message": "Cheque amount must be ₹50,000 or less"},
        ],
        "keywords": ["cheque", "check", "chek", "चेक", "धनादेश", "ચેક"],
        "source_document": CASH_SOP, "source_section": "4.1", "version": "3.2",
    },
    {
        "code": "PAY-SHORT-01", "category": "payment", "title": "Short payments and credit limit",
        "rule_text": "If a customer pays less than the amount due, the driver must get dispatcher approval before saving the delivery. "
                     "The unpaid amount is added to the customer's outstanding balance, which must stay within their credit limit "
                     "unless the dispatcher explicitly approves the breach.",
        "summaries": {
            "hinglish": "Kam payment par dispatcher ka approval chahiye; baaki amount shop ke udhaar mein judta hai.",
            "hi-IN": "कम भुगतान पर डिस्पैचर की मंज़ूरी चाहिए; बाकी रकम दुकान के उधार में जुड़ती है।",
            "en-IN": "Short payments need dispatcher approval; the balance is added to the shop's credit.",
            "mr-IN": "कमी पैसे मिळाल्यास डिस्पॅचरची मंजुरी लागते; उरलेली रक्कम दुकानाच्या उधारीत जाते.",
            "gu-IN": "ઓછી ચુકવણી માટે ડિસ્પેચરની મંજૂરી જોઈએ; બાકી રકમ દુકાનના ઉધારમાં ઉમેરાય છે.",
        },
        "conditions": [
            {"type": "approval_if", "when": "short_paise > 0", "message": "Any short payment needs approval"},
            {"type": "credit_limit", "message": "Outstanding must stay within the credit limit"},
        ],
        "keywords": ["short", "kam", "baaki", "udhaar", "credit", "later", "कम", "उधार", "बाकी", "कमी", "उधारी", "ઓછી", "ઉધાર", "બાકી"],
        "source_document": CASH_SOP, "source_section": "5.2", "version": "3.2",
    },
    {
        "code": "CASH-LIMIT-01", "category": "cash", "title": "Cash in hand limit",
        "rule_text": "A driver must not carry more than ₹1,00,000 in cash. Above this, the driver deposits cash at the depot or "
                     "the nearest partner bank before the next stop.",
        "summaries": {
            "hinglish": "₹1,00,000 se zyada cash saath mat rakho – depot ya bank mein jama karo.",
            "hi-IN": "₹1,00,000 से ज़्यादा कैश साथ न रखें – डिपो या बैंक में जमा करें।",
            "en-IN": "Don't carry more than ₹1,00,000 in cash – deposit it at the depot or bank.",
            "mr-IN": "₹1,00,000 पेक्षा जास्त रोख जवळ ठेवू नका – डेपो किंवा बँकेत जमा करा.",
            "gu-IN": "₹1,00,000 થી વધુ રોકડ સાથે ન રાખો – ડેપો અથવા બેંકમાં જમા કરો.",
        },
        "conditions": [{"type": "max_cash_in_hand", "max_paise": 1_00_000_00, "message": "Cash in hand must stay at or below ₹1,00,000"}],
        "keywords": ["cash", "limit", "deposit", "jama", "kitna cash", "कैश", "नकद", "जमा", "रोख", "રોકડ", "જમા"],
        "source_document": CASH_SOP, "source_section": "6.1", "version": "3.2",
    },
    {
        "code": "DMG-CLAIM-01", "category": "damage", "title": "Damage claims",
        "rule_text": "Every damaged unit must be recorded with a photo at the shop. Claims worth more than ₹5,000 need dispatcher "
                     "approval. Damaged goods are not charged to the customer.",
        "summaries": {
            "hinglish": "Har damage ki photo lo; ₹5,000 se upar ke claim par dispatcher ka approval chahiye.",
            "hi-IN": "हर डैमेज की फ़ोटो लें; ₹5,000 से ऊपर के क्लेम पर डिस्पैचर की मंज़ूरी चाहिए।",
            "en-IN": "Photograph every damaged unit; claims above ₹5,000 need dispatcher approval.",
            "mr-IN": "प्रत्येक खराब मालाचा फोटो घ्या; ₹5,000 वरील क्लेमसाठी डिस्पॅचरची मंजुरी लागते.",
            "gu-IN": "દરેક ડેમેજનો ફોટો લો; ₹5,000 થી વધુના ક્લેમ માટે ડિસ્પેચરની મંજૂરી જોઈએ.",
        },
        "conditions": [
            {"type": "photo_required", "message": "A photo is required for every damage claim"},
            {"type": "approval_above", "threshold_paise": 5_000_00, "message": "Claims above ₹5,000 need approval"},
        ],
        "keywords": ["damage", "damaged", "broken", "phoota", "toota", "claim", "photo", "डैमेज", "टूटा", "खराब", "क्लेम", "ડેમેજ", "તૂટેલું"],
        "source_document": DAMAGE_SOP, "source_section": "2.3", "version": "2.0",
    },
    {
        "code": "RET-REFUSED-01", "category": "returns", "title": "Refused or returned goods",
        "rule_text": "Goods the customer refuses are recorded as returned, brought back to the depot the same day, and booked for "
                     "re-delivery with the dispatcher. The customer is not charged for returned units.",
        "summaries": {
            "hinglish": "Wapas kiya maal usi din depot laao; dobara delivery dispatcher book karega.",
            "hi-IN": "वापस किया माल उसी दिन डिपो लाएँ; दोबारा डिलीवरी डिस्पैचर बुक करेगा।",
            "en-IN": "Bring refused goods back to the depot the same day; the dispatcher books re-delivery.",
            "mr-IN": "परत केलेला माल त्याच दिवशी डेपोत आणा; पुन्हा डिलिव्हरी डिस्पॅचर बुक करेल.",
            "gu-IN": "પાછો આપેલો માલ એ જ દિવસે ડેપો લાવો; ફરી ડિલિવરી ડિસ્પેચર બુક કરશે.",
        },
        "conditions": [{"type": "same_day_return", "message": "Returned goods must reach the depot the same day"}],
        "keywords": ["return", "returned", "refused", "wapas", "vapas", "lauta", "वापस", "परत", "પાછો", "re-delivery"],
        "source_document": DAMAGE_SOP, "source_section": "3.1", "version": "2.0",
    },
    {
        "code": "APP-UNDO-01", "category": "corrections", "title": "Correcting a saved delivery",
        "rule_text": "A driver can undo a saved delivery within 60 seconds from the app. After that, or once the customer has paid "
                     "the UPI link, only the dispatcher can make corrections.",
        "summaries": {
            "hinglish": "Save ke 60 second ke andar undo kar sakte ho; uske baad dispatcher hi badal sakta hai.",
            "hi-IN": "सेव के 60 सेकंड के अंदर अनडू कर सकते हैं; उसके बाद सिर्फ़ डिस्पैचर बदल सकता है।",
            "en-IN": "You can undo within 60 seconds of saving; after that only the dispatcher can change it.",
            "mr-IN": "सेव्ह केल्यानंतर 60 सेकंदांत अनडू करता येते; त्यानंतर फक्त डिस्पॅचर बदल करू शकतो.",
            "gu-IN": "સેવ પછી 60 સેકન્ડમાં અનડુ કરી શકો; પછી ફક્ત ડિસ્પેચર બદલી શકે.",
        },
        "conditions": [{"type": "time_window", "seconds": 60, "message": "Undo is possible for 60 seconds after saving"}],
        "keywords": ["undo", "galti", "mistake", "change", "correct", "badal", "गलती", "बदल", "चूक", "ભૂલ", "બદલ"],
        "source_document": APP_GUIDE, "source_section": "7", "version": "1.4",
    },
]

EFFECTIVE_FROM = date(2026, 11, 1)
