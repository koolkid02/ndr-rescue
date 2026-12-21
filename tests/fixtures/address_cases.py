"""Typed-address parsing cases. Synthetic; written for the test hooks, where every flow must
work from typed text alone. The first group is close to the samples' style, the second is messier
(no commas, lower case, landmark first, spaced pincode, mixed scripts). Telugu and Kannada are
in NATIVE_CHECK and need a native speaker's review."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AddrCase:
    id: str
    text: str
    line1: str | None
    landmark: str | None
    city: str | None
    pincode: str | None
    fmt: str  # none, valid_format, invalid_format, ambiguous
    house: bool


STANDARD: tuple[AddrCase, ...] = (
    AddrCase(
        "en-commas",
        "The address is wrong. It is Flat 302, Shanti Apartments, Sector 21, near SBI ATM, pincode 560038",
        "Flat 302, Shanti Apartments, Sector 21",
        "SBI ATM",
        None,
        "560038",
        "valid_format",
        True,
    ),
    AddrCase(
        "hinglish-postfix",
        "Address galat hai. Flat 302, Shanti Apartments, Sector 21, Reliance Fresh ke paas, pincode 226010",
        "Flat 302, Shanti Apartments, Sector 21",
        "Reliance Fresh",
        None,
        "226010",
        "valid_format",
        True,
    ),
    AddrCase(
        "en-house-number-missing-intro",
        "House no is missing. Full address: Flat 302, Shanti Apartments, Sector 21, landmark Government school, 40002",
        "Flat 302, Shanti Apartments, Sector 21",
        "Government school",
        None,
        None,
        "invalid_format",
        True,
    ),
    AddrCase(
        "hinglish-landmark-word",
        "Ghar ka number missing tha. House 14, 2nd Cross, Kamaraj Nagar, landmark Hanuman temple, pin 411021",
        "House 14, 2nd Cross, Kamaraj Nagar",
        "Hanuman temple",
        None,
        "411021",
        "valid_format",
        True,
    ),
    AddrCase(
        "bare-number-first",
        "108, Civil Lines, Mumbai 400013",
        "108, Civil Lines",
        None,
        "Mumbai",
        "400013",
        "valid_format",
        True,
    ),
    AddrCase(
        "house-code",
        "B-17, Green Park Extension, SBI ATM ke paas, pincode 110016",
        "B-17, Green Park Extension",
        "SBI ATM",
        None,
        "110016",
        "valid_format",
        True,
    ),
    AddrCase(
        "hi-devanagari",
        "फ्लैट 302, शांति अपार्टमेंट, सेक्टर 21, SBI ATM के पास, पिन 560038",
        "फ्लैट 302, शांति अपार्टमेंट, सेक्टर 21",
        "SBI ATM",
        None,
        "560038",
        "valid_format",
        True,
    ),
    AddrCase(
        "ta-tamil",
        "பிளாட் 12, காந்தி தெரு, அரசு பள்ளி அருகில், பின்கோடு 641012",
        "பிளாட் 12, காந்தி தெரு",
        "அரசு பள்ளி",
        None,
        "641012",
        "valid_format",
        True,
    ),
)

MESSY: tuple[AddrCase, ...] = (
    AddrCase(
        "no-commas",
        "Flat 302 Shanti Apartments Sector 21 near SBI ATM pincode 560038 Bengaluru",
        "Flat 302 Shanti Apartments Sector 21",
        "SBI ATM",
        "Bengaluru",
        "560038",
        "valid_format",
        True,
    ),
    AddrCase(
        "landmark-first-spaced-pin",
        "near SBI ATM, Flat 302 Shanti Apartments, 560 038",
        "Flat 302 Shanti Apartments",
        "SBI ATM",
        None,
        "560038",
        "valid_format",
        True,
    ),
    AddrCase(
        "postfix-landmark-first",
        "SBI ATM ke paas Plot 9 Lane 4 Shivaji Colony pin 411021",
        "Plot 9 Lane 4 Shivaji Colony",
        "SBI ATM",
        None,
        "411021",
        "valid_format",
        True,
    ),
    AddrCase(
        "lowercase",
        "house 14 2nd cross kamaraj nagar landmark hanuman temple pin 411 021",
        "house 14 2nd cross kamaraj nagar",
        "hanuman temple",
        None,
        "411021",
        "valid_format",
        True,
    ),
    AddrCase(
        "mixed-scripts",
        "Flat 302, शांति अपार्टमेंट, sector 21, SBI ATM के पास, पिन 560038",
        "Flat 302, शांति अपार्टमेंट, sector 21",
        "SBI ATM",
        None,
        "560038",
        "valid_format",
        True,
    ),
    AddrCase(
        "native-digits",
        "Flat ३०२, Gandhi Nagar, पिन ५६००३८",
        "Flat 302, Gandhi Nagar",
        None,
        None,
        "560038",
        "valid_format",
        True,
    ),
    AddrCase(
        "phone-is-not-a-pincode",
        "call 98765 43210, Flat 12, Gandhi Nagar",
        "Flat 12, Gandhi Nagar",
        None,
        None,
        None,
        "none",
        True,
    ),
    AddrCase(
        "two-different-pincodes",
        "pincode 560038 or maybe 560037, Flat 12 Gandhi Nagar",
        "Flat 12 Gandhi Nagar",
        None,
        None,
        None,
        "ambiguous",
        True,
    ),
    AddrCase(
        "no-house-number",
        "near temple, Gandhi Nagar",
        "Gandhi Nagar",
        "temple",
        None,
        None,
        "none",
        False,
    ),
    AddrCase(
        "house-cue-without-a-number",
        "House no is missing",
        None,
        None,
        None,
        None,
        "none",
        False,
    ),
    AddrCase(
        "pincode-only-reply",
        "Sorry, it is 400021",
        None,
        None,
        None,
        "400021",
        "valid_format",
        False,
    ),
    AddrCase(
        "five-digit-pincode-with-cue",
        "pincode 41102",
        None,
        None,
        None,
        None,
        "invalid_format",
        False,
    ),
    AddrCase(
        "two-cities-is-not-guessed",
        "Flat 5, Gandhi Nagar, Mumbai or Delhi, 400013",
        "Flat 5, Gandhi Nagar",
        None,
        None,
        "400013",
        "valid_format",
        True,
    ),
    AddrCase(
        "indiranagar-glued",
        "No 7, Indiranagar 2nd Stage, pin 560038",
        "No 7, Indiranagar 2nd Stage",
        None,
        None,
        "560038",
        "valid_format",
        True,
    ),
)

NATIVE_CHECK: tuple[AddrCase, ...] = (
    AddrCase(
        "te-telugu",
        "ఫ్లాట్ 302, గాంధీ నగర్, ప్రభుత్వ పాఠశాల దగ్గర, పిన్ 500032",
        "ఫ్లాట్ 302, గాంధీ నగర్",
        "ప్రభుత్వ పాఠశాల",
        None,
        "500032",
        "valid_format",
        True,
    ),
    AddrCase(
        "kn-kannada",
        "ಫ್ಲಾಟ್ 302, ಗಾಂಧಿ ನಗರ, ಸರ್ಕಾರಿ ಶಾಲೆ ಹತ್ತಿರ, ಪಿನ್ 560038",
        "ಫ್ಲಾಟ್ 302, ಗಾಂಧಿ ನಗರ",
        "ಸರ್ಕಾರಿ ಶಾಲೆ",
        None,
        "560038",
        "valid_format",
        True,
    ),
)
