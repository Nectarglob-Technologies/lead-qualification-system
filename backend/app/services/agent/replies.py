"""Everything the agent says in 17a: the configured question texts plus these fixed phrases.

No AI-written text, so the agent cannot make anything up. Hindi phrases are written in
Roman script (Hinglish), like the Hindi question texts in the Step 8 setup. A phrase missing
in a language falls back to English.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from app.services.agent.setup import Known, PointInfo

PHRASES: dict[str, dict[str, str]] = {
    "en": {
        "opening": (
            "Hi{name}, this is {brand}'s admissions assistant (an AI). You'd enquired about "
            "{programme}. Are you still exploring?"
        ),
        "ack_0": "Thanks!",
        "ack_1": "Got it.",
        "ack_2": "Great, thank you.",
        "not_understood": "Sorry, I didn't quite get that.",
        "confirm": "Our notes say: {value}. Is that right?",
        "corrected": "Thanks for correcting me.",
        "question_noted": "Good question. I've noted it for your counsellor, who can answer it.",
        "welcome_back": "Welcome back!",
        "not_now": "No problem! We'll check in with you later. Reply here any time.",
        "stop": "Done. You won't get any more messages from us. Take care!",
        "start_again": (
            "You're subscribed again on WhatsApp. Reply STOP at any time to stop messages."
        ),
        "confirm_stop": "Just to check: would you like us to stop messaging you?",
        "stay": "Thanks! Let's continue.",
        "wrong_number": "Sorry for the trouble. We'll remove this number from our list.",
        "not_interested": "No problem, thanks for letting us know. All the best!",
        "enrolled_elsewhere": "Thanks for letting us know, and congratulations! All the best.",
        "offer": (
            "Thanks for sharing. The {enquired} isn't a match for your profile{reason}, but "
            "our {programme} would fit well. Would you like to hear about it?"
        ),
        "offer_open": (
            "Thanks for sharing. Based on your profile, our {programme} would fit well. "
            "Would you like to hear about it?"
        ),
        "offer_again": "Would you like to hear about the {programme}?",
        "reroute_accepted": "Great, let's look at the {programme}.",
        "reroute_declined": (
            "Understood. Thanks for your time! We'll let you know if something suitable comes up."
        ),
        "not_eligible": (
            "Thank you for sharing. The {enquired} isn't a match for your profile{reason}, "
            "and none of our other programmes fit right now. We'll keep your details and let "
            "you know if something suitable comes up."
        ),
        "not_eligible_open": (
            "Thank you for sharing. None of our current programmes match your profile right "
            "now. We'll keep your details and let you know if something suitable comes up."
        ),
        "handover": "Sure, I'll ask a counsellor to contact you.",
        "handover_waiting": "Thanks! A counsellor will contact you soon.",
        "turn_limit": "Let me pass you to a counsellor who can help you further.",
        "done": "Thank you{name_part}! That's everything I needed. A counsellor will be in touch.",
        "done_details": (
            "Thank you{name_part}! That's everything I needed. A counsellor will share the "
            "details with you."
        ),
        "done_waiting": "Thanks! A counsellor will be in touch soon.",
        "fees_disclaimer": "A counsellor will confirm the latest fees.",
        "fees_noted": "Thanks for being open about it. I've noted this for your counsellor.",
        "objection_more": "A counsellor can tell you more about this.",
        "yes": "Yes",
        "no": "No",
        "yes_stop": "Yes, stop",
        "no_continue": "No, continue",
    },
    "hi": {
        "opening": (
            "Namaste{name}, main {brand} ka admissions assistant hoon (ek AI). Aapne "
            "{programme} ke baare mein poochha tha. Kya aap abhi bhi options dekh rahe hain?"
        ),
        "ack_0": "Dhanyavaad!",
        "ack_1": "Theek hai.",
        "ack_2": "Bahut accha, shukriya.",
        "not_understood": "Maaf kijiye, main theek se samajh nahi paaya.",
        "confirm": "Hamare notes mein likha hai: {value}. Kya yeh sahi hai?",
        "corrected": "Batane ke liye shukriya.",
        "question_noted": (
            "Accha sawaal hai. Maine yeh aapke counsellor ke liye note kar liya hai, woh "
            "aapko batayenge."
        ),
        "welcome_back": "Wapas aane ke liye shukriya!",
        "not_now": (
            "Koi baat nahi! Hum baad mein aapse baat karenge. Kabhi bhi yahan reply karein."
        ),
        "stop": "Theek hai. Ab aapko humse koi message nahi aayega. Dhyan rakhiye!",
        "start_again": (
            "Aap WhatsApp par phir se subscribe ho gaye hain. Messages band karne ke liye kabhi "
            "bhi STOP reply karein."
        ),
        "confirm_stop": (
            "Bas confirm kar loon: kya aap chahte hain ki hum message bhejna band karein?"
        ),
        "stay": "Shukriya! Aage badhte hain.",
        "wrong_number": "Pareshani ke liye maaf kijiye. Hum yeh number list se hata denge.",
        "not_interested": "Koi baat nahi, batane ke liye shukriya. All the best!",
        "enrolled_elsewhere": "Batane ke liye shukriya, aur badhaai ho! All the best.",
        "offer": (
            "Batane ke liye shukriya. {enquired} aapki profile se match nahi karta{reason}, "
            "lekin hamara {programme} aapke liye sahi rahega. Kya aap iske baare mein jaanna "
            "chahenge?"
        ),
        "offer_open": (
            "Batane ke liye shukriya. Aapki profile ke hisaab se hamara {programme} sahi "
            "rahega. Kya aap iske baare mein jaanna chahenge?"
        ),
        "offer_again": "Kya aap {programme} ke baare mein jaanna chahenge?",
        "reroute_accepted": "Bahut accha, chaliye {programme} ke baare mein baat karte hain.",
        "reroute_declined": (
            "Samajh gaya. Aapke samay ke liye shukriya! Kuch sahi option aaya to hum aapko "
            "batayenge."
        ),
        "not_eligible": (
            "Batane ke liye shukriya. {enquired} aapki profile se match nahi karta{reason}, "
            "aur abhi koi aur programme bhi sahi nahi baithta. Hum aapki details rakhenge aur "
            "sahi option aane par batayenge."
        ),
        "not_eligible_open": (
            "Batane ke liye shukriya. Abhi hamara koi programme aapki profile se match nahi "
            "karta. Hum aapki details rakhenge aur sahi option aane par batayenge."
        ),
        "handover": "Zaroor, main counsellor ko aapse contact karne ke liye bolta hoon.",
        "handover_waiting": "Shukriya! Counsellor jaldi aapse contact karenge.",
        "turn_limit": "Main aapko counsellor se connect karta hoon, woh aage madad karenge.",
        "done": (
            "Shukriya{name_part}! Mujhe sab jaankari mil gayi. Counsellor aapse contact karenge."
        ),
        "done_details": (
            "Shukriya{name_part}! Mujhe sab jaankari mil gayi. Counsellor aapko details bhejenge."
        ),
        "done_waiting": "Shukriya! Counsellor jaldi aapse baat karenge.",
        "fees_disclaimer": "Latest fees counsellor confirm karenge.",
        "fees_noted": "Batane ke liye shukriya. Maine yeh counsellor ke liye note kar liya hai.",
        "objection_more": "Counsellor aapko iske baare mein aur bata payenge.",
        "yes": "Haan",
        "no": "Nahi",
        "yes_stop": "Haan, band karo",
        "no_continue": "Nahi, continue",
    },
}
OPENING_REPLIES = {
    "en": ("Yes, still interested", "Not right now", "Stop messages"),
    "hi": ("Haan, interested hoon", "Abhi nahi", "Messages band karo"),
}


def phrase(key: str, language: str, **values: object) -> str:
    table = PHRASES.get(language) or PHRASES["en"]
    text = table.get(key) or PHRASES["en"][key]
    return text.format(**values)


@dataclass
class Reply:
    text: str
    quick_replies: list[str] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)  # knowledge-base passages used (17b)

    def as_dict(self) -> dict:
        return {
            "text": self.text,
            "quick_replies": list(self.quick_replies),
            "sources": list(self.sources),
        }


def join(*parts: str | None) -> str:
    return " ".join(p.strip() for p in parts if p and p.strip())


def ack(language: str, turn: int) -> str:
    return phrase(f"ack_{turn % 3}", language)


def yes_no_replies(language: str) -> list[str]:
    return [phrase("yes", language), phrase("no", language)]


def question(point: PointInfo, language: str) -> tuple[str, list[str]]:
    q = point.question(language)
    if q is None:
        return point.label, []
    return q.text, list(q.quick_replies)


def _number(value: Decimal | float | None) -> str:
    if value is None:
        return "-"
    return f"{float(value):g}"


def known_value(point: PointInfo, answer: Known) -> str:
    """How an answer reads in a confirmation: 'Parents decide', '64%', '4 years'."""
    option = point.option(answer.option_code)
    if option is not None:
        return option.label
    if answer.number is not None:
        if point.code == "graduation_pct":
            number = float(answer.number)
            return f"{number:g}" + (" CGPA" if number <= 10 else "%")
        if point.code == "work_experience_years":
            return f"{_number(answer.number)} years of work experience"
        return _number(answer.number)
    return answer.text or "-"


def confirm(point: PointInfo, answer: Known, language: str) -> Reply:
    value = f"{point.label}: {known_value(point, answer)}"
    return Reply(phrase("confirm", language, value=value), yes_no_replies(language))


def _reason(summary: str) -> str:
    summary = (summary or "").strip().rstrip(".")
    return f" ({summary})" if summary else ""


def offer(language: str, *, programme: str, enquired: str | None, summary: str) -> Reply:
    if enquired:
        text = phrase(
            "offer", language, enquired=enquired, programme=programme, reason=_reason(summary)
        )
    else:
        text = phrase("offer_open", language, programme=programme)
    return Reply(text, yes_no_replies(language))


def not_eligible(language: str, *, enquired: str | None, summary: str) -> Reply:
    if enquired:
        return Reply(phrase("not_eligible", language, enquired=enquired, reason=_reason(summary)))
    return Reply(phrase("not_eligible_open", language))


def opening(language: str, *, name: str | None, brand: str, programme: str | None) -> Reply:
    programme_text = programme or ("our programmes" if language == "en" else "hamare programmes")
    text = phrase(
        "opening",
        language,
        name=f" {name}" if name else "",
        brand=brand,
        programme=programme_text if language != "en" or not programme else f"the {programme}",
    )
    return Reply(text, list(OPENING_REPLIES.get(language) or OPENING_REPLIES["en"]))
