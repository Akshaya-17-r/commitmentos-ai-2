// Phase 19: menu language. Only the menus and tab bar are translated for now; pages stay in English.
import { useEffect, useState } from "react";

export type Lang = "en" | "hi" | "ta";
export const LANGS: [Lang, string][] = [["en", "English"], ["hi", "हिन्दी"], ["ta", "தமிழ்"]];

const T: Record<Exclude<Lang, "en">, Record<string, string>> = {
  hi: {
    Dashboard: "डैशबोर्ड", Assistant: "सहायक", Projects: "प्रोजेक्ट", Planning: "योजना", Timesheets: "टाइमशीट", Approvals: "मंज़ूरियाँ",
    Reports: "रिपोर्ट", Delegate: "काम सौंपें", Calendar: "कैलेंडर", Meetings: "मीटिंग", "My tasks": "मेरे काम", Email: "ईमेल",
    Leave: "छुट्टी", Holidays: "अवकाश", "My team": "मेरी टीम", "My teams": "मेरी टीमें", "My profile": "मेरी प्रोफ़ाइल", Employees: "कर्मचारी",
    "Import from Excel": "Excel से आयात", Integrations: "इंटीग्रेशन", "Sign-in activity": "साइन-इन गतिविधि", Home: "होम", Tasks: "काम",
    Time: "समय", More: "और", "Sign out": "साइन आउट", "Install app": "ऐप इंस्टॉल करें", Language: "भाषा",
  },
  ta: {
    Dashboard: "முகப்புப் பலகை", Assistant: "உதவியாளர்", Projects: "திட்டங்கள்", Planning: "திட்டமிடல்", Timesheets: "நேரத்தாள்",
    Approvals: "ஒப்புதல்கள்", Reports: "அறிக்கைகள்", Delegate: "பணி ஒப்படை", Calendar: "நாட்காட்டி", Meetings: "கூட்டங்கள்",
    "My tasks": "என் பணிகள்", Email: "மின்னஞ்சல்", Leave: "விடுப்பு", Holidays: "விடுமுறைகள்", "My team": "என் குழு", "My teams": "என் குழுக்கள்",
    "My profile": "என் சுயவிவரம்", Employees: "ஊழியர்கள்", "Import from Excel": "Excel-இலிருந்து இறக்கு", Integrations: "இணைப்புகள்",
    "Sign-in activity": "உள்நுழைவு செயல்பாடு", Home: "முகப்பு", Tasks: "பணிகள்", Time: "நேரம்", More: "மேலும்", "Sign out": "வெளியேறு",
    "Install app": "செயலியை நிறுவு", Language: "மொழி",
  },
};

function stored(): Lang {
  try { const v = localStorage.getItem("cos.lang"); if (v === "hi" || v === "ta") return v; } catch { /* storage off */ }
  return "en";
}

export function useLang() {
  const [lang, setLang] = useState<Lang>(stored);
  useEffect(() => {
    document.documentElement.lang = lang;
    try { localStorage.setItem("cos.lang", lang); } catch { /* storage off */ }
  }, [lang]);
  const tr = (s: string) => (lang === "en" ? s : T[lang][s] || s);
  return { lang, setLang, tr };
}
