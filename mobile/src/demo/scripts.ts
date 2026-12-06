/**
 * DEMO MODE – scripted voice. No microphone audio is processed and Gemini is not called in this phase.
 * Each script is what a driver would say at that stop, plus what the agent would extract from it.
 * The extracted values are sent to the REAL backend, so rules, approvals, ledger and undo are genuine.
 *
 * Languages: Hinglish, Hindi, English, Marathi, Gujarati only.
 */

import type { Delivery, LanguageCode, ProposeDeliveryBody, Stop } from "../../../contracts/src/api";

export type Segment = { text: string; kind?: "plain" | "wrong" | "fix" };

export interface Script {
  segments: Segment[];
  correction?: { from: string; to: string };
  confidence: number;
  /** First what the agent heard, then (optionally) the correction it applied. */
  propose: Omit<ProposeDeliveryBody, "driver_id" | "order_id">;
  revise?: Partial<ProposeDeliveryBody>;
  /** Set when this stop's script exists only in some languages and we fell back. */
  fallbackFrom?: LanguageCode;
}

const p = (text: string): Segment => ({ text, kind: "plain" });
const wrong = (text: string): Segment => ({ text, kind: "wrong" });
const fix = (text: string): Segment => ({ text, kind: "fix" });
const rupees = (paise: number) => (paise / 100).toLocaleString("en-IN");

const UNIT: Record<LanguageCode, Record<string, string>> = {
  hinglish: { carton: "cartons", tin: "tin", box: "box", bag: "bori" },
  "hi-IN": { carton: "कार्टन", tin: "टिन", box: "बॉक्स", bag: "बोरी" },
  "en-IN": { carton: "cartons", tin: "tins", box: "boxes", bag: "bags" },
  "mr-IN": { carton: "कार्टन", tin: "डबे", box: "बॉक्स", bag: "पोती" },
  "gu-IN": { carton: "કાર્ટન", tin: "ડબ્બા", box: "બોક્સ", bag: "બોરી" },
};

export function unitWord(lang: LanguageCode, unit: string): string {
  return UNIT[lang][unit] ?? unit;
}

/** Sharma Traders – the scenario from the submission deck, in all five languages. */
const HERO: Record<LanguageCode, Segment[]> = {
  hinglish: [p("Sharma Traders ka order deliver ho gaya, "), wrong("40 cartons"), p("… nahi nahi, "), fix("38"), p(". Do damage the. ₹12,000 cash liya, ₹5,000 UPI pe bhejo, baaki ₹2,000 kal denge.")],
  "hi-IN": [p("शर्मा ट्रेडर्स का ऑर्डर डिलीवर हो गया, "), wrong("40 कार्टन"), p("… नहीं नहीं, "), fix("38"), p("। दो डैमेज थे। ₹12,000 कैश लिया, ₹5,000 UPI पे भेजो, बाकी ₹2,000 कल देंगे।")],
  "en-IN": [p("Sharma Traders order delivered, "), wrong("40 cartons"), p("… no wait, "), fix("38"), p(". Two were damaged. Took ₹12,000 cash, send a ₹5,000 UPI link, the other ₹2,000 they will pay tomorrow.")],
  "mr-IN": [p("शर्मा ट्रेडर्सची ऑर्डर पोहोचवली, "), wrong("40 कार्टन"), p("… नाही नाही, "), fix("38"), p(". दोन खराब होते. ₹12,000 रोख घेतले, ₹5,000 UPI वर पाठवा, बाकी ₹2,000 उद्या देतील.")],
  "gu-IN": [p("શર્મા ટ્રેડર્સનો ઓર્ડર ડિલિવર થઈ ગયો, "), wrong("40 કાર્ટન"), p("… ના ના, "), fix("38"), p(". બે ડેમેજ હતા. ₹12,000 રોકડા લીધા, ₹5,000 UPI પર મોકલો, બાકી ₹2,000 કાલે આપશે.")],
};

/** Full quantity, full cash – generated for any stop, in all five languages. */
function cleanSegments(lang: LanguageCode, s: Stop): Segment[] {
  const u = unitWord(lang, s.lines[0]?.unit ?? "carton");
  const amt = rupees(s.invoice_paise);
  const c = s.customer_name;
  switch (lang) {
    case "hinglish": return [p(`${c} ka order de diya, poore ${s.ordered_qty} ${u}. ₹${amt} cash mil gaya.`)];
    case "hi-IN": return [p(`${c} का ऑर्डर दे दिया, पूरे ${s.ordered_qty} ${u}। ₹${amt} कैश मिल गया।`)];
    case "en-IN": return [p(`Delivered the ${c} order, all ${s.ordered_qty} ${u}. Collected ₹${amt} in cash.`)];
    case "mr-IN": return [p(`${c}ची ऑर्डर दिली, सगळे ${s.ordered_qty} ${u}. ₹${amt} रोख मिळाले.`)];
    case "gu-IN": return [p(`${c}નો ઓર્ડર આપી દીધો, પૂરા ${s.ordered_qty} ${u}. ₹${amt} રોકડા મળ્યા.`)];
  }
}

/** Exception stops on Ravi's route – scripted in Hinglish and English. */
const EXCEPTIONS: Record<string, Partial<Record<LanguageCode, Segment[]>> & { propose: Script["propose"] }> = {
  "ORD-1043": { // high-value damage
    hinglish: [p("Patel bhai ko 10 tin diye, 3 tin phoote hue the. ₹14,000 cash liya.")],
    "en-IN": [p("Gave Patel bhai 10 tins, 3 tins had burst. Took ₹14,000 cash.")],
    propose: { delivered_qty: 7, damaged_qty: 3, cash_paise: 14_000_00 },
  },
  "ORD-1044": { // short payment
    hinglish: [p("Joshi Medical ko 15 box diye. ₹20,000 cash diya, baaki Friday ko denge.")],
    "en-IN": [p("Delivered 15 boxes to Joshi Medical. They paid ₹20,000 cash, the rest on Friday.")],
    propose: { delivered_qty: 15, cash_paise: 20_000_00 },
  },
};

export function scriptFor(stop: Stop, lang: LanguageCode): Script {
  if (stop.order_code === "ORD-1042") {
    return {
      segments: HERO[lang],
      correction: { from: "40", to: "38" },
      confidence: 0.93,
      propose: { delivered_qty: 40, cash_paise: 12_000_00, upi_paise: 5_000_00 },
      revise: { delivered_qty: 38, damaged_qty: 2, upi_paise: 5_000_00 },
    };
  }
  const ex = EXCEPTIONS[stop.order_code];
  if (ex) {
    const own = ex[lang];
    return { segments: own ?? ex.hinglish ?? [], confidence: 0.9, propose: ex.propose, fallbackFrom: own ? undefined : "hinglish" };
  }
  return { segments: cleanSegments(lang, stop), confidence: 0.95, propose: { delivered_qty: stop.ordered_qty, cash_paise: stop.invoice_paise } };
}

/** What the agent says back, by delivery status – in the driver's language. */
export function agentLine(lang: LanguageCode, d: Delivery, unit: string, approvedNow = false): string {
  const c = d.customer_name;
  const u = unitWord(lang, unit);
  const n = d.delivered_qty;
  const dmg = d.damaged_qty;
  const cash = rupees(d.cash_paise);
  const upi = d.upi_paise ? rupees(d.upi_paise) : "";
  const prefix: Record<LanguageCode, string> = {
    hinglish: "Dispatcher ne approve kar diya. ", "hi-IN": "डिस्पैचर ने मंज़ूरी दे दी। ", "en-IN": "The dispatcher approved it. ",
    "mr-IN": "डिस्पॅचरने मंजुरी दिली. ", "gu-IN": "ડિસ્પેચરે મંજૂરી આપી. ",
  };
  const ready: Record<LanguageCode, string> = {
    hinglish: `Theek hai. ${c}: ${n} ${u} deliver${dmg ? `, ${dmg} damage ka claim` : ""}, ₹${cash} cash${upi ? ` aur ₹${upi} ka UPI link` : ""}. Save karun?`,
    "hi-IN": `ठीक है। ${c}: ${n} ${u} डिलीवर${dmg ? `, ${dmg} डैमेज का क्लेम` : ""}, ₹${cash} कैश${upi ? ` और ₹${upi} का UPI लिंक` : ""}। सेव करूँ?`,
    "en-IN": `Got it. ${c}: ${n} ${u} delivered${dmg ? `, claim for ${dmg} damaged` : ""}, ₹${cash} cash${upi ? ` and a UPI link for ₹${upi}` : ""}. Shall I save?`,
    "mr-IN": `ठीक आहे. ${c}: ${n} ${u} पोहोचले${dmg ? `, ${dmg} खराबचा क्लेम` : ""}, ₹${cash} रोख${upi ? ` आणि ₹${upi} ची UPI लिंक` : ""}. सेव्ह करू का?`,
    "gu-IN": `બરાબર. ${c}: ${n} ${u} ડિલિવર${dmg ? `, ${dmg} ડેમેજનો ક્લેમ` : ""}, ₹${cash} રોકડા${upi ? ` અને ₹${upi}ની UPI લિંક` : ""}. સેવ કરું?`,
  };
  const waiting: Record<LanguageCode, string> = {
    hinglish: "Ismein dispatcher ka approval chahiye. Maine request bhej di hai, thoda ruko.",
    "hi-IN": "इसमें डिस्पैचर की मंज़ूरी चाहिए। मैंने रिक्वेस्ट भेज दी है, थोड़ा रुकिए।",
    "en-IN": "This needs the dispatcher's approval. I've sent the request – please wait a moment.",
    "mr-IN": "यासाठी डिस्पॅचरची मंजुरी लागेल. मी विनंती पाठवली आहे, थोडं थांबा.",
    "gu-IN": "આ માટે ડિસ્પેચરની મંજૂરી જોઈએ. મેં વિનંતી મોકલી છે, થોડી રાહ જુઓ.",
  };
  const clarify: Record<LanguageCode, string> = {
    hinglish: "Numbers match nahi ho rahe – ek baar phir se batao.",
    "hi-IN": "संख्या मेल नहीं खा रही – एक बार फिर से बताइए।",
    "en-IN": "The numbers don't add up – please say that again.",
    "mr-IN": "आकडे जुळत नाहीत – पुन्हा एकदा सांगा.",
    "gu-IN": "આંકડા મળતા નથી – ફરી એક વાર કહો.",
  };
  const saved: Record<LanguageCode, string> = {
    hinglish: "Ho gaya! Delivery save ho gayi. 60 second tak undo kar sakte ho.",
    "hi-IN": "हो गया! डिलीवरी सेव हो गई। 60 सेकंड तक अनडू कर सकते हैं।",
    "en-IN": "Done! Delivery saved. You can undo for 60 seconds.",
    "mr-IN": "झालं! डिलिव्हरी सेव्ह झाली. 60 सेकंदांपर्यंत अनडू करू शकता.",
    "gu-IN": "થઈ ગયું! ડિલિવરી સેવ થઈ ગઈ. 60 સેકન્ડ સુધી અનડુ કરી શકો છો.",
  };
  const rejected: Record<LanguageCode, string> = {
    hinglish: "Dispatcher ne mana kar diya. Unse baat kar lo.",
    "hi-IN": "डिस्पैचर ने मना कर दिया। उनसे बात कर लीजिए।",
    "en-IN": "The dispatcher rejected this. Please speak to them.",
    "mr-IN": "डिस्पॅचरने नकार दिला. त्यांच्याशी बोला.",
    "gu-IN": "ડિસ્પેચરે ના પાડી. તેમની સાથે વાત કરો.",
  };
  const timedOut: Record<LanguageCode, string> = {
    hinglish: "Dispatcher ne time pe jawab nahi diya, isliye kuch save nahi hua. Maal aur paisa sambhal ke rakho aur dispatcher ko call karo.",
    "hi-IN": "डिस्पैचर ने समय पर जवाब नहीं दिया, इसलिए कुछ सेव नहीं हुआ। माल और पैसा संभालकर रखिए और डिस्पैचर को कॉल कीजिए।",
    "en-IN": "The dispatcher didn't answer in time, so nothing was saved. Keep the goods and cash safe and call the dispatcher.",
    "mr-IN": "डिस्पॅचरने वेळेत उत्तर दिलं नाही, म्हणून काहीही सेव्ह झालं नाही. माल आणि पैसे सांभाळून ठेवा आणि डिस्पॅचरला फोन करा.",
    "gu-IN": "ડિસ્પેચરે સમયસર જવાબ ન આપ્યો, તેથી કંઈ સેવ થયું નથી. માલ અને પૈસા સાચવીને રાખો અને ડિસ્પેચરને ફોન કરો.",
  };
  const expired = d.status === "rejected" && d.approvals.length > 0 && d.approvals.every((a) => a.status !== "rejected");
  switch (d.status) {
    case "pending_confirmation": return (approvedNow ? prefix[lang] : "") + ready[lang];
    case "pending_approval": return waiting[lang];
    case "needs_clarification": return clarify[lang];
    case "committed": return saved[lang];
    case "rejected": return expired ? timedOut[lang] : rejected[lang];
    default: return ready[lang];
  }
}
