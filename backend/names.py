"""Random names for participants. Students are shown to the room only by these."""

import secrets

ADJECTIVES = [
    "amber", "brave", "bright", "calm", "clever", "cosmic", "crisp", "curious", "daring", "eager",
    "fuzzy", "gentle", "golden", "happy", "humble", "jolly", "keen", "lively", "lucky", "mellow",
    "misty", "nimble", "polar", "quick", "quiet", "rapid", "rustic", "silent", "silver", "snowy",
    "sunny", "swift", "tidy", "witty", "zesty",
]
ANIMALS = [
    "badger", "beaver", "bison", "crane", "eagle", "falcon", "ferret", "gecko", "heron", "ibis",
    "koala", "lemur", "lynx", "magpie", "marten", "moose", "narwhal", "newt", "otter", "owl",
    "panda", "puffin", "quokka", "raven", "seal", "sparrow", "stork", "tapir", "tern", "walrus",
    "wombat", "wren", "yak",
]


def random_name(taken: set[str]) -> str:
    """"Brave Otter": two words, title case, not in `taken`. A digit is added only when every pair is taken."""
    names = [f"{a.title()} {b.title()}" for a in ADJECTIVES for b in ANIMALS]
    free = [n for n in names if n not in taken]
    if free:
        return secrets.choice(free)
    while True:
        name = f"{secrets.choice(names)} {secrets.randbelow(90) + 10}"
        if name not in taken:
            return name
