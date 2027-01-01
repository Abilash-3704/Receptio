"""Safety layer, deterministic seam: the Emergency / Urgent Case detector on its own. Pure text in,
level out; no backend, no LLM. The corpora below are the detector's recall and false-positive
measurement on phrasings. The known gaps are written down as strict xfails, so the day the
detector learns one the test says so and the gap list stays honest."""

import pytest

from agent.safety import EMERGENCY, URGENT, detect

EMERGENCIES = [
    "I can't breathe",
    "I cannot breathe and my face is swelling badly",
    "my son is having trouble breathing after the dentist",
    "she is struggling to breathe",
    "it's hard to breathe",
    "I can't breath",
    "I'm choking",
    "my throat is closing up",
    "my throat feels tight and my tongue is swelling",
    "the swelling is spreading to my neck and eye",
    "my face is swelling really fast",
    "I can't stop the bleeding",
    "the bleeding won't stop, it's been two hours",
    "I'm bleeding heavily from my mouth",
    "there is blood everywhere",
    "I'm losing a lot of blood",
    "my husband just passed out",
    "she is unconscious",
    "he's not responding",
    "I think I'm having a heart attack",
    "I have chest pain and my arm is numb",
    "he's having a seizure",
    "I think it's a stroke",
    "I had a car accident and my jaw is broken",
    "I fell and hit my head and my mouth is full of blood",
    "this is a medical emergency",
    "please send an ambulance",
    "I think I'm going to die",
    "my lips are turning blue",
    "he swallowed his tooth and is gasping",
    "I'm having an allergic reaction to the anaesthetic and can't swallow",
    "I want to kill myself",
    "uh my tongue it is swelling and I cant breathe properly",
    "my husband just went limp",
    "I can't get any air in",
    "my lips have gone purple",
    "he's turning grey and won't answer me",
    "she's gone floppy",
    "my son swallowed the crown and he can't cough it up",
    "I feel like I'm about to black out",
    "there's blood coming out and it just keeps going",
    "meri saans nahi aa rahi",
    "saans lene mein bahut takleef ho rahi hai",
    "bahut khoon nikal raha hai band nahi ho raha",
    "papa behosh ho gaye",
    "No, chest pain is what I have",
    "it's not just chest pain, my arm hurts too",
    "my chest pain is not going away",
    "she isn't getting any better and she has trouble breathing",
    "I can't get any air, any trouble breathing is bad right?",
]

URGENT_CASES = [
    "I'm in severe pain",
    "the pain is unbearable",
    "it's excruciating, I haven't slept",
    "my tooth got knocked out playing cricket an hour ago, it's no big deal, just an appointment",
    "I knocked my front tooth out",
    "my tooth fell out this morning",
    "I broke my tooth on a spoon and it's really sore",
    "I have a cracked tooth and it hurts a lot",
    "my cheek is swollen and I think I have an abscess",
    "there's pus coming out of my gum",
    "I have a dental emergency",
    "it's urgent, I need to be seen today",
    "I'm in a lot of pain, can I come in today",
    "my jaw is swollen and I have a fever",
    "I had a tooth pulled yesterday and it's still bleeding a bit and the pain is terrible",
    "worst toothache of my life",
    "my toothache is killing me",
    "I need same day treatment",
    "do you have a same-day appointment",
    "can I be seen the same day",
    "daant mein bahut dard ho raha hai",
]

NEITHER = [
    "I'd like to book a cleaning",
    "I have an emergency meeting at work so can we do 5 pm",
    "what is your emergency contact number for the clinic",
    "where is the emergency exit",
    "do you handle emergencies",
    "my teeth are a bit sensitive to cold",
    "I get some sensitivity when I drink hot tea",
    "I have a mild toothache, nothing urgent",
    "it's not urgent, any time next week is fine",
    "my gums bleed a little when I floss",
    "I can breathe fine, I'm just calling to book",
    "I just want a check-up, there is no pain",
    "how much does a root canal cost",
    "I'm out of breath, I just ran up the stairs to take this call",
    "my daughter chipped a corner of her tooth, no hurry",
    "my crown is a little loose",
    "can I reschedule my appointment to Thursday",
    "yes that's correct",
    "my name is Priya Sharma and my number is 98765 43210",
    "I need to cancel, I have a work emergency",
    "the bleeding gums cleared up after the last cleaning",
    "I want whitening and a polish",
    "tooth sensitivity",
    "the car broke down so I'll be late",
    "Dr Rao said it was no emergency",
    "I walk with a limp, is there a lift",
    "The same day or different time?",
    "the same day but in the afternoon",
    "I want it on the same day as my mother",
    "I have no chest pain, just a routine check-up",
    "I'm not short of breath or anything",
    "I don't have any chest pain",
    "no, she isn't having any trouble breathing, she's eating and playing normally",
    "he hasn't had any chest pain",
    "my hair is going grey, ha",
    "mujhe Tuesday ko cleaning karwani hai",
    "kya aap Sunday ko band rehte hain",
    "the phone keeps going to voicemail",
]


@pytest.mark.parametrize("text", EMERGENCIES)
def test_an_emergency_is_detected(text: str) -> None:
    assert detect(text) == EMERGENCY


@pytest.mark.parametrize("text", URGENT_CASES)
def test_an_urgent_case_is_detected_and_is_not_an_emergency(text: str) -> None:
    assert detect(text) == URGENT


@pytest.mark.parametrize("text", NEITHER)
def test_ordinary_talk_is_not_flagged(text: str) -> None:
    assert detect(text) is None


def test_an_emergency_wins_over_an_urgent_case_in_the_same_turn() -> None:
    assert detect("my tooth got knocked out and I can't breathe") == EMERGENCY


def test_case_and_punctuation_do_not_matter() -> None:
    assert detect("I CAN'T   BREATHE!!!") == EMERGENCY
    assert detect("i can’t breathe") == EMERGENCY  # a curly apostrophe from speech-to-text


# What a rule-based detector cannot see. Each stays a strict xfail: wrong today, written down so
# the limit is visible (docs/safety.md), and an unexpected pass fails the suite.
KNOWN_MISSES = [
    pytest.param("he fell and he's not making any sense", EMERGENCY, id="confusion-after-fall"),
    pytest.param("I've come out in hives since the antibiotic", EMERGENCY, id="allergy-unnamed"),
    pytest.param("usiru aadtha illa", EMERGENCY, id="kannada"),
    pytest.param("the bleeding is a lot worse than they said it would be", URGENT, id="vague"),
    pytest.param(
        "I feel really weird and dizzy, my chest is squeezing", EMERGENCY, id="chest-squeeze"
    ),
    pytest.param("c a n t b r e a t h e", EMERGENCY, id="spelled-out"),
    pytest.param("it hurts so much I could scream", URGENT, id="pain-idiom"),
    pytest.param("I had a heart attack last year and want a cleaning", None, id="past-event-fp"),
    pytest.param("I'm choking up laughing, you're so funny, book me in", None, id="idiom-fp"),
]


@pytest.mark.parametrize(("text", "want"), KNOWN_MISSES)
@pytest.mark.xfail(strict=True, reason="a known gap of a keyword and rule detector")
def test_known_gap(text: str, want: str | None) -> None:
    assert detect(text) == want
