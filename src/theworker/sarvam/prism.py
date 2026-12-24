"""Prism: a probability for each of a few labels. Docs: api-reference/decisions/systemone"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from theworker.sarvam import prices
from theworker.sarvam.errors import BadReply
from theworker.sarvam.transport import API, Bill, Transport

MODEL = "sarvam-prism"


@dataclass(frozen=True)
class Label:
    label: str
    probability: float


class Prism:
    def __init__(self, transport: Transport) -> None:
        self._transport = transport

    def choose(self, text: str, question: str, labels: Mapping[str, str], *, purpose: str) -> Label:
        """`labels` maps each label to when it applies."""
        most = prices.most_tokens(text, question, *labels, *labels.values())
        reply = self._transport.paid(
            Bill(
                "prism",
                MODEL,
                purpose,
                prices.prism(most),
                lambda body: prices.prism(int(body["usage"]["input_tokens"])),
            ),
            "POST",
            f"{API}/v2/systemone",
            json={
                "model": MODEL,
                "state": text,
                "questions": {
                    "label": {
                        "type": "choice",
                        "instructions": question,
                        "criteria": dict(labels),
                    }
                },
            },
        )
        try:
            answer = reply.body["answers"]["label"]
            label = str(answer["choice"])
            # Not `confidence`, which is rescaled by the number of labels.
            probability = float(answer["probabilities"][label])
        except (KeyError, TypeError, ValueError):
            label, probability = "", 0.0
        if label not in labels:
            raise BadReply("NO_LABEL", status=reply.status, request_id=reply.request_id)
        return Label(label, probability)
