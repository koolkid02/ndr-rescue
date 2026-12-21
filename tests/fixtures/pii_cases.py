"""Synthetic PII test cases. Every value here is made up; none comes from a real customer.

Each case: language, the customer's message, the strings that must NOT survive masking,
and the placeholders that must appear. Telugu and Kannada were written without a native
speaker: they live under tests/native_check and are marked for review.
"""

from __future__ import annotations

from dataclasses import dataclass

CUSTOMER = "Kavya Sharma"  # the order-record name used throughout


@dataclass(frozen=True)
class Case:
    id: str
    lang: str
    text: str
    secrets: tuple[str, ...]
    placeholders: tuple[str, ...]


# Phone 9876543210 written with each script's own digits.
DEVANAGARI = "९८७६५४३२१०"
TAMIL = "௯௮௭௬௫௪௩௨௧௦"
TELUGU = "౯౮౭౬౫౪౩౨౧౦"
KANNADA = "೯೮೭೬೫೪೩೨೧೦"

MAIN: tuple[Case, ...] = (
    Case(
        "en-phone-email-upi",
        "en",
        "Call me on 9876543210 or mail ravi.k@example.com, UPI ravi@okaxis",
        ("9876543210", "ravi.k@example.com", "ravi@okaxis"),
        ("{phone}", "{email}", "{upi}"),
    ),
    Case(
        "en-plus91-spaced",
        "en",
        "My number is +91 98765 43210, please call after 6",
        ("98765 43210", "+91"),
        ("{phone}",),
    ),
    Case(
        "en-name-order-record",
        "en",
        "This is for Kavya Sharma, deliver tomorrow",
        ("Kavya", "Sharma"),
        ("{name}",),
    ),
    Case(
        "en-name-cue",
        "en",
        "my name is Ravi Menon and my wife Anita will receive it",
        ("Ravi", "Menon", "Anita"),
        ("{name}",),
    ),
    Case(
        "en-maps-link",
        "en",
        "Here is my location https://maps.app.goo.gl/AbCd1234 and 12.971598, 77.594566",
        ("maps.app.goo.gl", "12.971598", "77.594566"),
        ("{link}", "{address}"),
    ),
    Case(
        "en-ids",
        "en",
        "aadhaar 2345 6789 0123 pan ABCDE1234F card 4111 1111 1111 1111",
        ("2345 6789 0123", "ABCDE1234F", "4111 1111 1111 1111"),
        ("{id_number}",),
    ),
    Case(
        "hinglish-phone-name",
        "hinglish",
        "mera number 98765-43210 hai, mera naam Suresh Kumar hai, kal bhej do",
        ("98765-43210", "Suresh", "Kumar"),
        ("{phone}", "{name}"),
    ),
    Case(
        "hinglish-address",
        "hinglish",
        "Address galat hai. Flat 302, Shanti Apartments, Sector 21, Reliance Fresh ke paas, pincode 226010",
        ("302", "Shanti", "Sector 21", "Reliance", "226010"),
        ("{address}", "{landmark}", "{pincode}"),
    ),
    Case(
        "hi-native-digits-name",
        "hi",
        f"मेरा नंबर {DEVANAGARI} है, मेरा नाम सुरेश कुमार है",
        (DEVANAGARI, "सुरेश", "कुमार"),
        ("{phone}", "{name}"),
    ),
    Case(
        "hi-address-pincode",
        "hi",
        "मकान 14, गांधी नगर, हनुमान मंदिर के पास, पिन ४११०२१",
        ("14", "गांधी", "हनुमान", "४११०२१"),
        ("{address}", "{landmark}", "{pincode}"),
    ),
    Case(
        "ta-native-digits-name",
        "ta",
        f"என் எண் {TAMIL}, என் பெயர் ராஜேஷ் குமார்",
        (TAMIL, "ராஜேஷ்", "குமார்"),
        ("{phone}", "{name}"),
    ),
    Case(
        "ta-address-landmark",
        "ta",
        "பிளாட் 12, காந்தி தெரு, அரசு பள்ளி அருகில், பின்கோடு 641012",
        ("12", "காந்தி", "அரசு", "641012"),
        ("{address}", "{landmark}", "{pincode}"),
    ),
)

# Written without a native speaker. Each must pass, and each needs a human check.
NATIVE_CHECK: tuple[Case, ...] = (
    Case(
        "te-native-digits-name",
        "te",
        f"నా నంబర్ {TELUGU}, నా పేరు రాజేష్ కుమార్",
        (TELUGU, "రాజేష్", "కుమార్"),
        ("{phone}", "{name}"),
    ),
    Case(
        "te-address-landmark",
        "te",
        "ఫ్లాట్ 302, గాంధీ నగర్, ప్రభుత్వ పాఠశాల దగ్గర, పిన్ 500032",
        ("302", "గాంధీ", "ప్రభుత్వ", "500032"),
        ("{address}", "{landmark}", "{pincode}"),
    ),
    Case(
        "te-relative-cue",
        "te",
        "నా భార్య ప్రియ ఇంట్లో ఉంటుంది",
        ("ప్రియ",),
        ("{name}",),
    ),
    Case(
        "kn-native-digits-name",
        "kn",
        f"ನನ್ನ ಸಂಖ್ಯೆ {KANNADA}, ನನ್ನ ಹೆಸರು ರಾಜೇಶ್ ಕುಮಾರ್",
        (KANNADA, "ರಾಜೇಶ್", "ಕುಮಾರ್"),
        ("{phone}", "{name}"),
    ),
    Case(
        "kn-address-landmark",
        "kn",
        "ಫ್ಲಾಟ್ 302, ಗಾಂಧಿ ನಗರ, ಸರ್ಕಾರಿ ಶಾಲೆ ಹತ್ತಿರ, ಪಿನ್ 560038",
        ("302", "ಗಾಂಧಿ", "ಸರ್ಕಾರಿ", "560038"),
        ("{address}", "{landmark}", "{pincode}"),
    ),
    Case(
        "kn-relative-cue",
        "kn",
        "ನನ್ನ ಹೆಂಡತಿ ಪ್ರಿಯಾ ಮನೆಯಲ್ಲಿ ಇರುತ್ತಾರೆ",
        ("ಪ್ರಿಯಾ",),
        ("{name}",),
    ),
)

# Messier typed addresses: missing commas, lower case, mixed scripts, spaced pincodes,
# landmark first. These guided the cue lists, so they are a development set.
MESSY: tuple[Case, ...] = (
    Case(
        "messy-no-commas",
        "en",
        "Flat 302 Shanti Apartments Sector 21 near SBI ATM pincode 560038",
        ("302", "Shanti", "Sector 21", "SBI", "560038"),
        ("{address}", "{landmark}", "{pincode}"),
    ),
    Case(
        "messy-landmark-first-spaced-pin",
        "en",
        "near SBI ATM, Flat 302 Shanti Apartments, 560 038",
        ("302", "Shanti", "SBI", "560 038"),
        ("{address}", "{landmark}", "{pincode}"),
    ),
    Case(
        "messy-postfix-landmark-first",
        "hinglish",
        "SBI ATM ke paas Plot 9 Lane 4 Shivaji Colony pin 411021",
        ("SBI", "Shivaji", "411021", "Plot 9"),
        ("{address}", "{landmark}", "{pincode}"),
    ),
    Case(
        "messy-lowercase",
        "en",
        "house 14 2nd cross kamaraj nagar landmark hanuman temple pin 411 021",
        ("14", "kamaraj", "hanuman", "411 021"),
        ("{address}", "{landmark}", "{pincode}"),
    ),
    Case(
        "messy-mixed-scripts",
        "hinglish",
        "Flat 302, शांति अपार्टमेंट, sector 21, SBI ATM के पास, पिन 560038",
        ("302", "शांति", "SBI", "560038"),
        ("{address}", "{landmark}", "{pincode}"),
    ),
    Case(
        "messy-bare-house-number",
        "en",
        "Address: 108, Civil Lines 400013",
        ("108", "Civil", "400013"),
        ("{address}", "{pincode}"),
    ),
    Case(
        "messy-five-digit-pincode",
        "en",
        "landmark Government school, 40002",
        ("Government", "40002"),
        ("{landmark}", "{pincode}"),
    ),
    Case(
        "messy-house-code",
        "hinglish",
        "B-17, Green Park Extension, SBI ATM ke paas, pincode 110016",
        ("B-17", "Green Park", "SBI", "110016"),
        ("{address}", "{landmark}", "{pincode}"),
    ),
)
