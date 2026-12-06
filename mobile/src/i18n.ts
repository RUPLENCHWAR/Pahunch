/** Screen text in the driver's chosen language (Hinglish, Hindi, English, Marathi, Gujarati). */
import type { LanguageCode } from "../../contracts/src/api";

type Dict = Record<string, string>;

const en: Dict = {
  inv_open: "Open", inv_settled: "Settled", inv_partially_paid: "Partly paid", inv_disputed: "Disputed",
  loadingRoute: "Loading today's route…", noVehicle: "No vehicle", cashInHand: "Cash in hand", speakIn: "Language",
  activeStop: "Active delivery · stop {n} of {total}", next: "Next", collect: "Collect {amount}", openDelivery: "Open delivery",
  allDone: "All stops done for today 🎉", todaysRoute: "Today's route · {done} of {total} done", switchDriver: "Demo: switch driver",
  switchHint: "Each demo driver has a different preferred language.", newOrder: "New order: {list} – added by the dispatcher",
  driver: "Driver", stop: "Stop {n}", alsoCalled: "{city} · also called “{alias}”", expectedPayment: "Expected payment",
  invoice: "Invoice {n}", orderNumber: "Order number", invoiceQty: "Invoice quantity", invoiceStatus: "Invoice status",
  tip: "Tip: say everything in one go – quantity, damage, cash and UPI. You can correct yourself mid-sentence.",
  talkLive: "🎤 Talk to Pahunch (live)", talkAgainDup: "Talk to Pahunch again (duplicate check)", scripted: "Scripted demo (no mic)",
  closedNote: "This order is already closed. Closing it again shows the duplicate-order check.",
  status_assigned: "To deliver", status_delivered: "Delivered", status_partially_delivered: "Partly delivered",
  status_failed: "Failed", status_cancelled: "Cancelled",
  banner: "LIVE · voice by Gemini · UPI and order system are sandbox",
  sayAll: "Say everything in one go: {qty}, damage, cash, UPI.", connecting: "Connecting to Gemini…", callEnded: "Call ended.",
  agentSpeaking: "Pahunch is speaking – you can interrupt.", micMuted: "Mic muted.", listening: "Listening…",
  replyMs: "Reply started {ms} ms after you stopped", startTalking: "🎤 Start talking", talkAgain: "🎤 Talk again",
  backToRoute: "Back to today's route", mute: "Mute mic", unmute: "Unmute mic", endCall: "End call",
  typeHere: "Or type here (noisy place)…", send: "Send", you: "You", connected: "Connected to Gemini Live in {ms} ms – speak now.",
  interrupted: "You interrupted – listening.", reconnecting: "Network dropped – reconnecting…", reconnected: "Reconnected.",
  delivered: "Delivered", damaged: "Damaged", cash: "Cash", upiAtShop: "UPI collected at shop", upiPaid: "UPI paid",
  upiLink: "UPI link sent (sandbox)", short: "Short", undo: "Undo ({s}s)", ofTotal: "{a} of {b}",
  micBlocked: "Microphone permission is blocked. Allow the microphone for Pahunch and try again.",
  st_needs_clarification: "Needs a clearer answer", st_pending_confirmation: "Waiting for your “yes”",
  st_pending_approval: "Waiting for the dispatcher", st_committed: "Saved", st_undone: "Undone", st_rejected: "Rejected by dispatcher",
  st_cancelled: "Cancelled", st_expired: "Approval timed out",
  step_get_order_details: "Order found", step_validate_delivery: "Invoice checked", step_close_delivery: "Delivery recorded",
  step_undo_delivery_transaction: "Undo", step_get_company_policy: "Policy checked", step_request_damage_photo: "Photo requested",
};

const hinglish: Dict = {
  ...en,
  inv_open: "Baaki hai", inv_settled: "Poora mila", inv_partially_paid: "Thoda mila", inv_disputed: "Vivaad",
  loadingRoute: "Aaj ka route load ho raha hai…", noVehicle: "Gaadi nahi", cashInHand: "Haath mein cash", speakIn: "Bhasha",
  activeStop: "Abhi ki delivery · stop {n} / {total}", next: "Agla", collect: "{amount} lena hai", openDelivery: "Delivery kholo",
  allDone: "Aaj ke saare stop ho gaye 🎉", todaysRoute: "Aaj ka route · {total} mein se {done} ho gaye", switchDriver: "Demo: driver badlo",
  switchHint: "Har demo driver ki bhasha alag hai.", newOrder: "Naya order: {list} – dispatcher ne joda",
  driver: "Driver", stop: "Stop {n}", alsoCalled: "{city} · log kehte hain “{alias}”", expectedPayment: "Kitna paisa lena hai",
  invoice: "Bill {n}", orderNumber: "Order number", invoiceQty: "Bill ki quantity", invoiceStatus: "Bill ka status",
  tip: "Tip: sab ek saath bolo – quantity, damage, cash aur UPI. Beech mein galti sudhaar sakte ho.",
  talkLive: "🎤 Pahunch se baat karo (live)", talkAgainDup: "Phir se baat karo (duplicate check)", scripted: "Scripted demo (bina mic)",
  closedNote: "Yeh order band ho chuka hai. Dobara band karne par duplicate check dikhega.",
  status_assigned: "Deliver karna hai", status_delivered: "Deliver ho gaya", status_partially_delivered: "Aadha deliver",
  status_failed: "Nahi hua", status_cancelled: "Cancel",
  banner: "LIVE · Gemini se awaaz · UPI aur order system sandbox hain",
  sayAll: "Sab ek saath bolo: {qty}, damage, cash, UPI.", connecting: "Gemini se jud raha hai…", callEnded: "Call khatam.",
  agentSpeaking: "Pahunch bol raha hai – aap beech mein bol sakte ho.", micMuted: "Mic band hai.", listening: "Sun raha hoon…",
  replyMs: "Aapke rukne ke {ms} ms baad jawab shuru", startTalking: "🎤 Bolna shuru karo", talkAgain: "🎤 Phir se bolo",
  backToRoute: "Aaj ke route par wapas", mute: "Mic band karo", unmute: "Mic chalu karo", endCall: "Call band karo",
  typeHere: "Ya yahan likho (shor ho to)…", send: "Bhejo", you: "Aap", connected: "Gemini Live se juda ({ms} ms) – ab boliye.",
  interrupted: "Aapne beech mein bola – sun raha hoon.", reconnecting: "Network gaya – phir se jud raha hai…", reconnected: "Phir se jud gaya.",
  delivered: "Deliver hua", damaged: "Damage", cash: "Cash", upiAtShop: "UPI dukaan par mila", upiPaid: "UPI mil gaya",
  upiLink: "UPI link bheja (sandbox)", short: "Kam mila", undo: "Undo ({s} sec)", ofTotal: "{b} mein se {a}",
  micBlocked: "Mic ki permission band hai. Pahunch ko mic allow karke phir try karo.",
  st_needs_clarification: "Saaf jawab chahiye", st_pending_confirmation: "Aapke “haan” ka intezaar",
  st_pending_approval: "Dispatcher ka intezaar", st_committed: "Save ho gaya", st_undone: "Undo ho gaya", st_rejected: "Dispatcher ne mana kiya",
  st_cancelled: "Cancel", st_expired: "Approval ka time khatam",
  step_get_order_details: "Order mila", step_validate_delivery: "Bill check hua", step_close_delivery: "Delivery record hui",
  step_undo_delivery_transaction: "Undo", step_get_company_policy: "Niyam dekha", step_request_damage_photo: "Photo maangi",
};

const hi: Dict = {
  ...en,
  inv_open: "बाकी है", inv_settled: "पूरा मिला", inv_partially_paid: "आंशिक मिला", inv_disputed: "विवाद",
  loadingRoute: "आज का रूट लोड हो रहा है…", noVehicle: "गाड़ी नहीं", cashInHand: "हाथ में नकद", speakIn: "भाषा",
  activeStop: "अभी की डिलीवरी · स्टॉप {n} / {total}", next: "अगला", collect: "{amount} लेने हैं", openDelivery: "डिलीवरी खोलें",
  allDone: "आज के सारे स्टॉप पूरे 🎉", todaysRoute: "आज का रूट · {total} में से {done} पूरे", switchDriver: "डेमो: ड्राइवर बदलें",
  switchHint: "हर डेमो ड्राइवर की भाषा अलग है।", newOrder: "नया ऑर्डर: {list} – डिस्पैचर ने जोड़ा",
  driver: "ड्राइवर", stop: "स्टॉप {n}", alsoCalled: "{city} · लोग कहते हैं “{alias}”", expectedPayment: "कितना पैसा लेना है",
  invoice: "बिल {n}", orderNumber: "ऑर्डर नंबर", invoiceQty: "बिल की मात्रा", invoiceStatus: "बिल की स्थिति",
  tip: "सुझाव: सब एक साथ बोलें – मात्रा, डैमेज, नकद और UPI। बीच में गलती सुधार सकते हैं।",
  talkLive: "🎤 पहुँच से बात करें (लाइव)", talkAgainDup: "फिर से बात करें (डुप्लिकेट जाँच)", scripted: "स्क्रिप्टेड डेमो (बिना माइक)",
  closedNote: "यह ऑर्डर बंद हो चुका है। दोबारा बंद करने पर डुप्लिकेट जाँच दिखेगी।",
  status_assigned: "डिलीवर करना है", status_delivered: "डिलीवर हो गया", status_partially_delivered: "आंशिक डिलीवरी",
  status_failed: "नहीं हुआ", status_cancelled: "रद्द",
  banner: "लाइव · Gemini की आवाज़ · UPI और ऑर्डर सिस्टम सैंडबॉक्स हैं",
  sayAll: "सब एक साथ बोलें: {qty}, डैमेज, नकद, UPI।", connecting: "Gemini से जुड़ रहा है…", callEnded: "कॉल खत्म।",
  agentSpeaking: "पहुँच बोल रहा है – आप बीच में बोल सकते हैं।", micMuted: "माइक बंद है।", listening: "सुन रहा हूँ…",
  replyMs: "आपके रुकने के {ms} ms बाद जवाब शुरू", startTalking: "🎤 बोलना शुरू करें", talkAgain: "🎤 फिर से बोलें",
  backToRoute: "आज के रूट पर वापस", mute: "माइक बंद करें", unmute: "माइक चालू करें", endCall: "कॉल बंद करें",
  typeHere: "या यहाँ लिखें (शोर हो तो)…", send: "भेजें", you: "आप", connected: "Gemini Live से जुड़ा ({ms} ms) – अब बोलिए।",
  interrupted: "आपने बीच में बोला – सुन रहा हूँ।", reconnecting: "नेटवर्क गया – फिर से जुड़ रहा है…", reconnected: "फिर से जुड़ गया।",
  delivered: "डिलीवर", damaged: "डैमेज", cash: "नकद", upiAtShop: "UPI दुकान पर मिला", upiPaid: "UPI मिल गया",
  upiLink: "UPI लिंक भेजा (सैंडबॉक्स)", short: "कम मिला", undo: "पूर्ववत करें ({s} से.)", ofTotal: "{b} में से {a}",
  micBlocked: "माइक की अनुमति बंद है। पहुँच को माइक की अनुमति देकर फिर कोशिश करें।",
  st_needs_clarification: "साफ़ जवाब चाहिए", st_pending_confirmation: "आपके “हाँ” का इंतज़ार",
  st_pending_approval: "डिस्पैचर का इंतज़ार", st_committed: "सेव हो गया", st_undone: "पूर्ववत हुआ", st_rejected: "डिस्पैचर ने मना किया",
  st_cancelled: "रद्द", st_expired: "मंज़ूरी का समय खत्म",
  step_get_order_details: "ऑर्डर मिला", step_validate_delivery: "बिल जाँचा", step_close_delivery: "डिलीवरी दर्ज",
  step_undo_delivery_transaction: "पूर्ववत", step_get_company_policy: "नियम देखा", step_request_damage_photo: "फ़ोटो माँगी",
};

const mr: Dict = {
  ...en,
  inv_open: "बाकी आहे", inv_settled: "पूर्ण मिळाले", inv_partially_paid: "अंशतः मिळाले", inv_disputed: "वाद",
  loadingRoute: "आजचा रूट लोड होत आहे…", noVehicle: "गाडी नाही", cashInHand: "हातातील रोख", speakIn: "भाषा",
  activeStop: "सध्याची डिलिव्हरी · स्टॉप {n} / {total}", next: "पुढील", collect: "{amount} घ्यायचे आहेत", openDelivery: "डिलिव्हरी उघडा",
  allDone: "आजचे सर्व स्टॉप पूर्ण 🎉", todaysRoute: "आजचा रूट · {total} पैकी {done} पूर्ण", switchDriver: "डेमो: ड्रायव्हर बदला",
  switchHint: "प्रत्येक डेमो ड्रायव्हरची भाषा वेगळी आहे.", newOrder: "नवीन ऑर्डर: {list} – डिस्पॅचरने जोडली",
  driver: "ड्रायव्हर", stop: "स्टॉप {n}", alsoCalled: "{city} · लोक म्हणतात “{alias}”", expectedPayment: "किती पैसे घ्यायचे",
  invoice: "बिल {n}", orderNumber: "ऑर्डर नंबर", invoiceQty: "बिलातील संख्या", invoiceStatus: "बिलाची स्थिती",
  tip: "टीप: सगळं एकदम सांगा – संख्या, खराब माल, रोख आणि UPI. मध्येच चूक दुरुस्त करू शकता.",
  talkLive: "🎤 पहुँचशी बोला (लाइव्ह)", talkAgainDup: "पुन्हा बोला (डुप्लिकेट तपासणी)", scripted: "स्क्रिप्टेड डेमो (माइकशिवाय)",
  closedNote: "ही ऑर्डर आधीच बंद झाली आहे. पुन्हा बंद केल्यास डुप्लिकेट तपासणी दिसेल.",
  status_assigned: "डिलिव्हर करायची", status_delivered: "डिलिव्हर झाली", status_partially_delivered: "अर्धवट डिलिव्हरी",
  status_failed: "झाली नाही", status_cancelled: "रद्द",
  banner: "लाइव्ह · Gemini चा आवाज · UPI आणि ऑर्डर सिस्टम सँडबॉक्स आहेत",
  sayAll: "सगळं एकदम सांगा: {qty}, खराब माल, रोख, UPI.", connecting: "Gemini शी जोडत आहे…", callEnded: "कॉल संपला.",
  agentSpeaking: "पहुँच बोलत आहे – तुम्ही मध्येच बोलू शकता.", micMuted: "माइक बंद आहे.", listening: "ऐकत आहे…",
  replyMs: "तुम्ही थांबल्यानंतर {ms} ms मध्ये उत्तर सुरू", startTalking: "🎤 बोलायला सुरुवात करा", talkAgain: "🎤 पुन्हा बोला",
  backToRoute: "आजच्या रूटवर परत", mute: "माइक बंद करा", unmute: "माइक चालू करा", endCall: "कॉल बंद करा",
  typeHere: "किंवा इथे लिहा (गोंगाट असल्यास)…", send: "पाठवा", you: "तुम्ही", connected: "Gemini Live शी जोडले ({ms} ms) – आता बोला.",
  interrupted: "तुम्ही मध्येच बोललात – ऐकत आहे.", reconnecting: "नेटवर्क गेले – पुन्हा जोडत आहे…", reconnected: "पुन्हा जोडले.",
  delivered: "डिलिव्हर", damaged: "खराब", cash: "रोख", upiAtShop: "UPI दुकानात मिळाले", upiPaid: "UPI मिळाले",
  upiLink: "UPI लिंक पाठवली (सँडबॉक्स)", short: "कमी मिळाले", undo: "रद्द करा ({s} से.)", ofTotal: "{b} पैकी {a}",
  micBlocked: "माइकची परवानगी बंद आहे. पहुँचला माइकची परवानगी द्या आणि पुन्हा प्रयत्न करा.",
  st_needs_clarification: "स्पष्ट उत्तर हवे", st_pending_confirmation: "तुमच्या “हो” ची वाट",
  st_pending_approval: "डिस्पॅचरची वाट", st_committed: "सेव्ह झाले", st_undone: "रद्द केले", st_rejected: "डिस्पॅचरने नाकारले",
  st_cancelled: "रद्द", st_expired: "मंजुरीची वेळ संपली",
  step_get_order_details: "ऑर्डर सापडली", step_validate_delivery: "बिल तपासले", step_close_delivery: "डिलिव्हरी नोंदवली",
  step_undo_delivery_transaction: "रद्द", step_get_company_policy: "नियम पाहिला", step_request_damage_photo: "फोटो मागितला",
};

const gu: Dict = {
  ...en,
  inv_open: "બાકી છે", inv_settled: "પૂરું મળ્યું", inv_partially_paid: "થોડું મળ્યું", inv_disputed: "વિવાદ",
  loadingRoute: "આજનો રૂટ લોડ થઈ રહ્યો છે…", noVehicle: "ગાડી નથી", cashInHand: "હાથમાં રોકડ", speakIn: "ભાષા",
  activeStop: "હાલની ડિલિવરી · સ્ટોપ {n} / {total}", next: "આગળ", collect: "{amount} લેવાના છે", openDelivery: "ડિલિવરી ખોલો",
  allDone: "આજના બધા સ્ટોપ પૂરા 🎉", todaysRoute: "આજનો રૂટ · {total} માંથી {done} પૂરા", switchDriver: "ડેમો: ડ્રાઇવર બદલો",
  switchHint: "દરેક ડેમો ડ્રાઇવરની ભાષા અલગ છે.", newOrder: "નવો ઓર્ડર: {list} – ડિસ્પેચરે ઉમેર્યો",
  driver: "ડ્રાઇવર", stop: "સ્ટોપ {n}", alsoCalled: "{city} · લોકો કહે છે “{alias}”", expectedPayment: "કેટલા પૈસા લેવાના",
  invoice: "બિલ {n}", orderNumber: "ઓર્ડર નંબર", invoiceQty: "બિલની સંખ્યા", invoiceStatus: "બિલની સ્થિતિ",
  tip: "ટીપ: બધું એક સાથે કહો – સંખ્યા, ખરાબ માલ, રોકડ અને UPI. વચ્ચે ભૂલ સુધારી શકો છો.",
  talkLive: "🎤 પહુંચ સાથે વાત કરો (લાઇવ)", talkAgainDup: "ફરી વાત કરો (ડુપ્લિકેટ ચકાસણી)", scripted: "સ્ક્રિપ્ટેડ ડેમો (માઇક વગર)",
  closedNote: "આ ઓર્ડર પહેલેથી બંધ છે. ફરી બંધ કરવાથી ડુપ્લિકેટ ચકાસણી દેખાશે.",
  status_assigned: "ડિલિવર કરવાનો", status_delivered: "ડિલિવર થયો", status_partially_delivered: "અડધી ડિલિવરી",
  status_failed: "ન થયો", status_cancelled: "રદ",
  banner: "લાઇવ · Gemini નો અવાજ · UPI અને ઓર્ડર સિસ્ટમ સેન્ડબોક્સ છે",
  sayAll: "બધું એક સાથે કહો: {qty}, ખરાબ માલ, રોકડ, UPI.", connecting: "Gemini સાથે જોડાઈ રહ્યું છે…", callEnded: "કોલ પૂરો.",
  agentSpeaking: "પહુંચ બોલે છે – તમે વચ્ચે બોલી શકો છો.", micMuted: "માઇક બંધ છે.", listening: "સાંભળું છું…",
  replyMs: "તમે અટક્યા પછી {ms} ms માં જવાબ શરૂ", startTalking: "🎤 બોલવાનું શરૂ કરો", talkAgain: "🎤 ફરી બોલો",
  backToRoute: "આજના રૂટ પર પાછા", mute: "માઇક બંધ કરો", unmute: "માઇક ચાલુ કરો", endCall: "કોલ બંધ કરો",
  typeHere: "અથવા અહીં લખો (ઘોંઘાટ હોય તો)…", send: "મોકલો", you: "તમે", connected: "Gemini Live સાથે જોડાયું ({ms} ms) – હવે બોલો.",
  interrupted: "તમે વચ્ચે બોલ્યા – સાંભળું છું.", reconnecting: "નેટવર્ક ગયું – ફરી જોડાઈ રહ્યું છે…", reconnected: "ફરી જોડાયું.",
  delivered: "ડિલિવર", damaged: "ખરાબ", cash: "રોકડ", upiAtShop: "UPI દુકાને મળ્યું", upiPaid: "UPI મળ્યું",
  upiLink: "UPI લિંક મોકલી (સેન્ડબોક્સ)", short: "ઓછું મળ્યું", undo: "રદ કરો ({s} સે.)", ofTotal: "{b} માંથી {a}",
  micBlocked: "માઇકની પરવાનગી બંધ છે. પહુંચને માઇકની પરવાનગી આપીને ફરી પ્રયાસ કરો.",
  st_needs_clarification: "સ્પષ્ટ જવાબ જોઈએ", st_pending_confirmation: "તમારા “હા” ની રાહ",
  st_pending_approval: "ડિસ્પેચરની રાહ", st_committed: "સેવ થયું", st_undone: "રદ કર્યું", st_rejected: "ડિસ્પેચરે ના પાડી",
  st_cancelled: "રદ", st_expired: "મંજૂરીનો સમય પૂરો",
  step_get_order_details: "ઓર્ડર મળ્યો", step_validate_delivery: "બિલ ચકાસ્યું", step_close_delivery: "ડિલિવરી નોંધાઈ",
  step_undo_delivery_transaction: "રદ", step_get_company_policy: "નિયમ જોયો", step_request_damage_photo: "ફોટો માંગ્યો",
};

const DICTS: Record<LanguageCode, Dict> = { hinglish, "hi-IN": hi, "en-IN": en, "mr-IN": mr, "gu-IN": gu };

export function t(lang: LanguageCode, key: string, vars: Record<string, string | number> = {}): string {
  const s = DICTS[lang]?.[key] ?? en[key] ?? key;
  return s.replace(/\{(\w+)\}/g, (_, k: string) => String(vars[k] ?? `{${k}}`));
}

/** Names in the driver's script (Devanagari for Hindi/Marathi, Gujarati script for Gujarati). */
const NAMES: Record<string, { hi: string; mr: string; gu: string }> = {
  "Pahunch": { hi: "पहुँच", mr: "पहुँच", gu: "પહોંચ" },
  "Gupta Stores": { hi: "गुप्ता स्टोर्स", mr: "गुप्ता स्टोअर्स", gu: "ગુપ્તા સ્ટોર્સ" },
  "Sharma Traders": { hi: "शर्मा ट्रेडर्स", mr: "शर्मा ट्रेडर्स", gu: "શર્મા ટ્રેડર્સ" },
  "Patel Kirana": { hi: "पटेल किराना", mr: "पटेल किराणा", gu: "પટેલ કરિયાણા" },
  "Joshi Medical": { hi: "जोशी मेडिकल", mr: "जोशी मेडिकल", gu: "જોશી મેડિકલ" },
  "Mehta Wholesale": { hi: "मेहता होलसेल", mr: "मेहता होलसेल", gu: "મહેતા હોલસેલ" },
  "Verma Kirana": { hi: "वर्मा किराना", mr: "वर्मा किराणा", gu: "વર્મા કરિયાણા" },
  "City Mart": { hi: "सिटी मार्ट", mr: "सिटी मार्ट", gu: "સિટી માર્ટ" },
  "Deshmukh Provisions": { hi: "देशमुख प्रोविज़न्स", mr: "देशमुख प्रोव्हिजन्स", gu: "દેશમુખ પ્રોવિઝન્સ" },
  "Madhuban Traders": { hi: "मधुबन ट्रेडर्स", mr: "मधुबन ट्रेडर्स", gu: "મધુબન ટ્રેડર્સ" },
  "Shyam Traders": { hi: "श्याम ट्रेडर्स", mr: "श्याम ट्रेडर्स", gu: "શ્યામ ટ્રેડર્સ" },
  "Ravi Kumar": { hi: "रवि कुमार", mr: "रवी कुमार", gu: "રવિ કુમાર" },
  "Arjun Verma": { hi: "अर्जुन वर्मा", mr: "अर्जुन वर्मा", gu: "અર્જુન વર્મા" },
  "Sana Kulkarni": { hi: "सना कुलकर्णी", mr: "सना कुलकर्णी", gu: "સના કુલકર્ણી" },
  "Kiran Patel": { hi: "किरण पटेल", mr: "किरण पटेल", gu: "કિરણ પટેલ" },
  "Neha D'Souza": { hi: "नेहा डिसूज़ा", mr: "नेहा डिसूझा", gu: "નેહા ડિસોઝા" },
  "Kaushal": { hi: "कौशल", mr: "कौशल", gu: "કૌશલ" },
  "Rohan": { hi: "रोहन", mr: "रोहन", gu: "રોહન" },
  "Indore": { hi: "इंदौर", mr: "इंदूर", gu: "ઇન્દોર" },
  "Wheat atta 10 kg": { hi: "गेहूँ आटा 10 किलो", mr: "गव्हाचे पीठ 10 किलो", gu: "ઘઉંનો લોટ 10 કિલો" },
  "Refined oil 15 L": { hi: "रिफ़ाइंड तेल 15 लीटर", mr: "रिफाइंड तेल 15 लिटर", gu: "રિફાઇન્ડ તેલ 15 લિટર" },
  "Soap bars, box of 72": { hi: "साबुन, 72 का डिब्बा", mr: "साबण, 72 चा बॉक्स", gu: "સાબુ, 72 નું બોક્સ" },
  "Sugar 50 kg": { hi: "चीनी 50 किलो", mr: "साखर 50 किलो", gu: "ખાંડ 50 કિલો" },
  "Tata Ace (mini truck)": { hi: "टाटा एस (मिनी ट्रक)", mr: "टाटा एस (मिनी ट्रक)", gu: "ટાટા એસ (મિની ટ્રક)" },
  "Mahindra Bolero Pik-Up": { hi: "महिंद्रा बोलेरो पिक-अप", mr: "महिंद्रा बोलेरो पिक-अप", gu: "મહિન્દ્રા બોલેરો પિક-અપ" },
  "Ashok Leyland Dost": { hi: "अशोक लेलैंड दोस्त", mr: "अशोक लेलँड दोस्त", gu: "અશોક લેલેન્ડ દોસ્ત" },
  "Piaggio Ape (3-wheeler)": { hi: "पियाजियो एपे (तीन पहिया)", mr: "पियाजिओ एपे (तीनचाकी)", gu: "પિયાજિયો એપે (ત્રણ પૈડાં)" },
  "Sharma ji": { hi: "शर्मा जी", mr: "शर्मा जी", gu: "શર્મા જી" }, "Gupta ji": { hi: "गुप्ता जी", mr: "गुप्ता जी", gu: "ગુપ્તા જી" },
  "Patel bhai": { hi: "पटेल भाई", mr: "पटेल भाई", gu: "પટેલ ભાઈ" }, "Joshi ji": { hi: "जोशी जी", mr: "जोशी जी", gu: "જોશી જી" },
  "Mehta seth": { hi: "मेहता सेठ", mr: "मेहता शेठ", gu: "મહેતા શેઠ" }, "Verma ji": { hi: "वर्मा जी", mr: "वर्मा जी", gu: "વર્મા જી" },
  "Deshmukh kaka": { hi: "देशमुख काका", mr: "देशमुख काका", gu: "દેશમુખ કાકા" }, "Kaushal ji": { hi: "कौशल जी", mr: "कौशल जी", gu: "કૌશલ જી" },
  "Rohan ji": { hi: "रोहन जी", mr: "रोहन जी", gu: "રોહન જી" },
};
const SCRIPT: Partial<Record<LanguageCode, RegExp>> = { "hi-IN": /[ऀ-ॿ]/, "mr-IN": /[ऀ-ॿ]/, "gu-IN": /[઀-૿]/ };

/** A name (shop, person, product, city) in the chosen language's script; aliases in that script are used for new shops. */
export function nm(lang: LanguageCode, name: string | null | undefined, aliases: string[] = []): string {
  if (!name) return "";
  const k = lang === "hi-IN" ? "hi" : lang === "mr-IN" ? "mr" : lang === "gu-IN" ? "gu" : null;
  if (!k) return name;
  const hit = NAMES[name]?.[k];
  if (hit) return hit;
  const re = SCRIPT[lang];
  const alias = re ? aliases.find((a) => re.test(a)) : undefined;
  return alias ?? name;
}
