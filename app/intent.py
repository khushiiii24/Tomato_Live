"""Small multinomial Naive Bayes router for the three read-only support tools."""

import math
import re
from collections import Counter

TRAINING = {
    "classify_delay": "why late delayed delay taking long slow stuck waiting overdue hasn't arrived yet wrong problem reason still waiting late delay why",
    "get_tracking": "where location rider map track tracking eta when arrive arrival delivery time how far distance minutes reach coming driver where eta",
    "get_order": "paid pay payment refund cost bill accepted status placed cancelled total receipt price amount preparing confirmed food restaurant ready payment",
}
COUNTS = {tool: Counter(words.split()) for tool, words in TRAINING.items()}
VOCAB = set().union(*COUNTS.values())


def choose(question):
    words = [w for w in re.findall("[a-z]+", question.lower()) if w in VOCAB]
    if not words:
        return "get_order"

    def score(tool):
        counts = COUNTS[tool]
        return sum(
            math.log((counts[w] + 1) / (counts.total() + len(VOCAB))) for w in words
        )

    return max(COUNTS, key=score)
