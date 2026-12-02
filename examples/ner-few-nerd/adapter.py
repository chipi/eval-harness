"""ML vs LLM named-entity recognition on Few-NERD. The seam for this example.

Set-valued scoring lives in `examples/_shared/extraction.py`. What is HERE is the task:
eight entity types, the providers that can produce a set of them, and the JSON contract
the hosted arms are held to.

    provider: litellm       a hosted model asked for a JSON array.    cost > 0
    provider: gliner        zero-shot NER, CALLER supplies the labels. cost 0. Needs gliner.
    provider: span_marker   fine-tuned ON Few-NERD.                    cost 0. Needs torch.
    provider: capitalized   maximal runs of capitalised tokens.        cost 0. Needs nothing.
    provider: nothing       predicts no entities at all.               cost 0. Needs nothing.

WHAT THIS TASK BREAKS THAT CLASSIFICATION DID NOT

  1. THE OUTPUT IS STRUCTURED, so the parser can fail at the level of the ITEM rather than
     the label. A classification arm that answers badly still answers one thing; an arm
     here can emit a JSON array that does not parse, and then it has no answer at all.
     `parsed` is a quality metric for that reason, and `_parse_entities` is deliberately
     forgiving about the wrappers models put round JSON -- fenced code blocks, a leading
     "Here are the entities:", a trailing comma -- because none of those are the task.

  2. THE FLOOR IS NOT 1/k. 15% of Few-NERD sentences contain no entities, so an arm that
     predicts NOTHING scores exactly the empty-gold rate. That is the `nothing` arm, and
     like `constant` before it, it is a calibration check on the scorer before it is a
     baseline on the task.

  3. TWO QUALITY METRICS THAT DISAGREE BY CONSTRUCTION. `f1` requires the right span AND
     the right type; `untyped_f1` requires only the span. Their difference is
     `type_penalty`, and it separates a detection problem from a labelling one -- two
     failures with the same score and completely different fixes.
"""

from __future__ import annotations

import json
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "_shared"))

import gateway  # noqa: E402
from codehash import code_digest  # noqa: E402
from extraction import (  # noqa: E402
    METRIC_DESCRIPTIONS,
    METRIC_KINDS,
    PRIMARY_METRIC,
    normalizer_sha256,
    score_sets,
    scorer_sha256,
)

__all__ = ["call_system", "prompts", "score", "warmup", "fingerprint", "scorer_id",
           "PRIMARY_METRIC", "METRIC_KINDS", "TRANSIENT_MARKERS"]

TRANSIENT_MARKERS = ("model is warming up", "no instances available", "upstream")

#: Few-NERD's eight coarse types, in the dataset's own order. These strings are what the
#: gold reference files contain and what the prompt offers the model.
LABELS = ["art", "building", "event", "location", "organization", "other", "person",
          "product"]

#: The most frequent type in the corpus, used by the `capitalized` baseline as its guess.
#: Measured on the pilot slice (location 40 of 149), not chosen to flatter it.
MAJORITY_TYPE = "location"


@dataclass
class Result:
    output: str
    tokens_in: Optional[int] = None
    tokens_out: Optional[int] = None
    cost_usd: Optional[float] = None
    latency_ms: Optional[float] = None
    extra: Dict[str, float] = field(default_factory=dict)
    meta: Dict[str, Any] = field(default_factory=dict)


# ── the prompt ───────────────────────────────────────────────────────────────
_PROMPT_CACHE: Dict[str, str] = {}


def _prompt(params: Dict[str, Any]) -> str:
    if params.get("prompt"):
        return str(params["prompt"])
    rel = str(params.get("prompt_file") or "prompt.txt")
    path = (HERE / rel).resolve()
    if str(path) not in _PROMPT_CACHE:
        if not path.is_file():
            raise SystemExit(f"prompt file not found: {path}")
        _PROMPT_CACHE[str(path)] = path.read_text(encoding="utf-8").strip()
    return _PROMPT_CACHE[str(path)]


def _prompt_sha256(params: Dict[str, Any]) -> str:
    import hashlib  # noqa: PLC0415

    return hashlib.sha256(_prompt(params).encode()).hexdigest()


# ── parsing a model's answer into a set ──────────────────────────────────────
_FENCE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.S)
_TRAILING_COMMA = re.compile(r",\s*([\]}])")
#: An unquoted object key, as emitted by llama_m. Anchored on the preceding brace or
#: comma so it cannot touch text INSIDE a quoted string value.
_BARE_KEY = re.compile(r"([{,]\s*)([A-Za-z_][A-Za-z0-9_]*)\s*:")


def _balanced_arrays(body: str) -> List[str]:
    """Every top-level bracket-balanced span in `body`, left to right.

    Replaces a greedy `\\[.*\\]` that spanned from the first "[" to the last "]" in the
    whole reply, which turned `[{...}] See [1]` into one unparseable blob. Nesting is
    counted rather than matched by regex, because an entity list is not a regular
    language and pretending otherwise is what produced the bug.

    An unterminated "[" ends the scan: a reply cut off mid-array has no further
    candidates, and that is the truncation case the parser must keep refusing.
    """
    out: List[str] = []
    i = 0
    while True:
        start = body.find("[", i)
        if start == -1:
            return out
        depth = 0
        end = None
        for j in range(start, len(body)):
            if body[j] == "[":
                depth += 1
            elif body[j] == "]":
                depth -= 1
                if depth == 0:
                    end = j + 1
                    break
        if end is None:
            # AN UNCLOSED "[" IS NOT THE END OF THE SCAN. Returning here stopped at the
            # first bracket that never closes, so a reply that opens a fragment and then
            # emits a complete array was read as having none:
            #   Output: [{"text": "Hagar", "type": "[{"text": "Hagar", "type": "person"}]
            # glm_l wrote exactly that, finish_reason=stop at 89 tokens -- not a
            # truncation, a restart. Skip past the stray "[" and keep looking.
            #
            # Truncation protection is unchanged: a reply cut off mid-array has no LATER
            # balanced array either, so the scan still comes back empty. Verified across
            # all 48 unreadable rows -- this recovers exactly one item and no other.
            i = start + 1
            continue
        out.append(body[start:end])
        i = end


def _parse_entities(text: str) -> Optional[List[dict]]:
    """A model's answer as a list of {text, type}, or None if it cannot be read.

    None is not "found nothing" -- an empty list is that, and on this corpus finding
    nothing is often CORRECT. None means the output was not a set at all, which is a
    different failure and is counted separately as `parsed`.

    Forgiving about wrappers and strict about content. A fenced code block, a preamble, a
    trailing comma -- none of those are the task, and refusing them would measure JSON
    etiquette instead of entity recognition. But an object that is not {text, type} is
    dropped rather than guessed at.
    """
    if not text or not text.strip():
        return None
    body = text.strip()
    fenced = _FENCE.search(body)
    if fenced:
        body = fenced.group(1).strip()
    # EVERY BALANCED ARRAY IS A CANDIDATE, IN ORDER, AND THE FIRST THAT READS AS
    # ENTITIES WINS.
    #
    # `_ARRAY` was `\[.*\]` with DOTALL -- greedy, so it spanned from the first "["
    # to the LAST "]" in the whole reply. Two real failures followed from that:
    #
    #   `[{...}] See [1]`      one match covering both brackets and the prose between
    #                          them, which is not JSON, so a correct answer scored zero.
    #   llama_l self-correcting  it emitted a malformed array, wrote "Here is the
    #                          correct output:", then a VALID one. The greedy match
    #                          swallowed both and parsed neither.
    #
    # Scanning balanced arrays left to right and taking the first that PARSES handles
    # both without guessing: the courtesy-sentence case is satisfied by the first array,
    # and the self-correction case falls through the broken one to the good one.
    #
    # THE SHAPE TEST IS LOAD-BEARING, not tidiness. "See [1]" yields the perfectly valid
    # JSON `[1]`, and the loop below drops non-dict items -- so it would arrive as an
    # EMPTY set and be scored as "correctly found nothing", which on this corpus is a
    # free 1.0 on the 15% of items whose gold is empty. That is the exact bug this
    # example already shipped once. An array counts only if it is empty or every element
    # is an object with a "text" key.
    #
    # What is still NOT repaired: prose, and arrays truncated mid-object. glm_l writes
    # 2,300-token essays and runs out of tokens with `[{"text": "Corfu International` and
    # no closing bracket. There is no answer there to recover, and inventing one would be
    # mining entities out of an explanation.
    candidates = _balanced_arrays(body)
    if not candidates and not body.lstrip().startswith("{"):
        # Not an array anywhere and not a bare object either: nothing here to read as a
        # set. A bare object falls through and is handled below as a one-element set.
        return None
    # Repairs are tried in order, each strictly more forgiving than the last, and every
    # one of them fixes a failure OBSERVED on the pilot slice rather than an imagined one:
    #
    #   trailing comma   `[{...},]`  -- common, harmless
    #   unquoted key     llama_m emitted `{"text": "Palm Beach County",type: "location"}`.
    #                    Invalid JSON and completely unambiguous. Refusing it scores a
    #                    correct answer as zero and measures JSON etiquette.
    #
    # What is NOT repaired: prose. glm_l writes 2,300-token essays reasoning aloud and
    # never emits an array at all. There is nothing there to parse, and a "repair" that
    # dug entities out of an explanation would be inventing answers the model never gave.
    for body in (candidates or [body]):
      for candidate in (body,
                        _TRAILING_COMMA.sub(r"\1", body),
                        _BARE_KEY.sub(r'\1"\2":', _TRAILING_COMMA.sub(r"\1", body))):
        try:
            parsed = json.loads(candidate)
        except ValueError:
            continue
        # A DOUBLY-WRAPPED ARRAY IS STILL ONE ARRAY. deepseek_m answered
        # `[[{...}, {...}]]`. Both the old code and my first version of this shape test
        # got it wrong in different ways -- the old one dropped the inner list as a
        # non-object and returned an EMPTY set, scoring six found entities as "found
        # nothing"; the shape test then refused it outright. Unwrap and read it.
        while (isinstance(parsed, list) and len(parsed) == 1
               and isinstance(parsed[0], list)):
            parsed = parsed[0]
        # ENTITY-SHAPED, OR KEEP LOOKING -- see the note above on "See [1]".
        #
        # AT LEAST ONE entity-shaped element, not all of them. Requiring all was my
        # first attempt and it broke two answers that were perfectly readable: llama_s
        # emitted a valid list with one stray bare string among the objects, which the
        # item loop below already drops. The point of this test is to reject an array
        # that contains NO entities at all -- `[1]` from "See [1]" -- not to demand
        # tidiness from one that does.
        if isinstance(parsed, list) and parsed and not any(
                isinstance(e, dict) and "text" in e for e in parsed):
            break
        # A BARE OBJECT IS A ONE-ELEMENT SET. deepseek_s answered
        # `{"text": "p", "type": "other"}` with no enclosing array -- a well-formed,
        # readable answer that the old code threw away because it required a list.
        if isinstance(parsed, dict):
            parsed = [parsed]
        if not isinstance(parsed, list):
            return None
        out = []
        for item in parsed:
            if isinstance(item, dict):
                txt = item.get("text") or item.get("entity") or item.get("name")
                kind = item.get("type") or item.get("label") or item.get("category")
                if txt:
                    out.append({"text": str(txt), "type": str(kind or "")})
            elif isinstance(item, str) and item.strip():
                # A bare string is a span with no type. Kept, and it will simply fail the
                # typed match -- which is the honest outcome, not an error.
                out.append({"text": item, "type": ""})
        return out
    return None


def _parser_sha256() -> str:
    """The parser AND the four regexes it repairs with.

    `getsource` returns only the `def` block, so editing `_BARE_KEY` -- which is what
    decides whether llama_m's unquoted-key output parses at all -- changed every score
    and left this hash identical. Found by review, not by us.

    AND THE SAME BUG CAME BACK THROUGH THE FIX FOR IT. Round 2 moved the array
    extraction out of `_parse_entities` into `_balanced_arrays`, and did not add it
    here. Gutting `_balanced_arrays` entirely -- returning [] for every input, so no
    answer parses -- left this digest byte-identical. The hash covered a regex that
    round 2 had made dead (`_ARRAY`, still defined and hashed and used nowhere) and not
    the function that replaced it. Found by external review in round 3.

    The lesson is narrower than "hash everything": a hash over a NAMED LIST of
    functions silently stops covering the code when the code is refactored, and nothing
    about the refactor looks like it touches provenance.
    """
    from codehash import code_digest  # noqa: PLC0415

    return code_digest(_parse_entities, _balanced_arrays, consts={
        "_FENCE": _FENCE,
        "_TRAILING_COMMA": _TRAILING_COMMA, "_BARE_KEY": _BARE_KEY})


# ── providers ────────────────────────────────────────────────────────────────
def _nothing(text: str, params: Dict[str, Any]) -> Result:
    """Predicts no entities, ever.

    Scores exactly the share of sentences whose gold is also empty -- 0.1429 on the pilot
    slice. Any other value means the scorer's empty-set conventions are wrong, and no
    other row in the table can be trusted until this one reads right.
    """
    return Result(output="[]", cost_usd=0.0, meta={"predicted": []})


_CAP_RUN = re.compile(r"\b([A-Z][\w&.'-]*(?:\s+[A-Z][\w&.'-]*)*)")
#: Sentence-initial and other capitalised non-entities that the heuristic would otherwise
#: emit constantly. Written from English orthography, NOT from reading the slice.
_CAP_STOP = frozenset({"the", "a", "an", "in", "on", "at", "of", "and", "he", "she",
                       "it", "they", "this", "that", "his", "her", "their", "i"})


def _capitalized(text: str, params: Dict[str, Any]) -> Result:
    """Maximal runs of capitalised tokens, all guessed as the majority type.

    The NER analogue of LEAD-3: a rule anybody would write in ten minutes, included so the
    ladder has a floor that is not zero. It will have decent recall on `person` and
    `location`, terrible precision on sentence-initial words, and type accuracy no better
    than the corpus's majority class -- which is exactly the shape of result worth seeing
    next to a model that costs money.
    """
    kind = str(params.get("label", MAJORITY_TYPE))
    found = []
    for m in _CAP_RUN.finditer(text):
        span = m.group(1).strip()
        if span.casefold() in _CAP_STOP or len(span) < 2:
            continue
        found.append({"text": span, "type": kind})
    return Result(output=json.dumps(found), cost_usd=0.0, meta={"predicted": found})


_MODEL: Any = None
_MODEL_KEY: Optional[tuple] = None


def _gliner(text: str, params: Dict[str, Any]) -> Result:
    """Zero-shot NER where the CALLER supplies the label set.

    The reason this example can ask the ML-vs-LLM question that DBpedia could not. Most
    off-the-shelf NER models predict their own training taxonomy -- CoNLL's four types,
    OntoNotes' eighteen -- and comparing them here would need a lossy mapping onto
    Few-NERD's eight. GLiNER is handed the eight directly, so the comparison is clean and
    the model has still never seen this dataset.
    """
    global _MODEL, _MODEL_KEY
    key = ("gliner", params.get("model"), params.get("revision"), params.get("precision"))
    if _MODEL is None or _MODEL_KEY != key:
        from gliner import GLiNER  # noqa: PLC0415
        from hf_identity import apply_precision  # noqa: PLC0415

        # The revision was never passed on, so a pinned config still downloaded `main`.
        rev = {"revision": params["revision"]} if params.get("revision") else {}
        _MODEL = apply_precision(GLiNER.from_pretrained(params["model"], **rev),
                                 params.get("precision"))
        _MODEL_KEY = key
    threshold = float(params.get("threshold", 0.5))
    found = [{"text": e["text"], "type": e["label"]}
             for e in _MODEL.predict_entities(text, list(LABELS), threshold=threshold)]
    return Result(output=json.dumps(found), cost_usd=0.0, meta={"predicted": found})


def _span_marker(text: str, params: Dict[str, Any]) -> Result:
    """A model fine-tuned ON Few-NERD. The in-distribution specialist.

    Predicts the FINE taxonomy (66 types), which maps down to the coarse eight
    deterministically -- `person-actor` -> `person` -- because the fine labels are
    literally `coarse-detail`. That mapping is declared here rather than assumed, and it
    is in the fingerprint: getting it wrong would silently retype every prediction.
    """
    global _MODEL, _MODEL_KEY
    key = ("span_marker", params.get("model"), params.get("revision"), params.get("precision"))
    if _MODEL is None or _MODEL_KEY != key:
        from hf_identity import apply_precision  # noqa: PLC0415
        from span_marker import SpanMarkerModel  # noqa: PLC0415

        # PIN BY SNAPSHOT, NOT BY KWARG. SpanMarker forwards `revision=` to the loading of
        # its underlying encoder -- a DIFFERENT Hub repository, where this repository's
        # commit does not exist -- and the load then fails ("Unrecognized model in
        # numind/generic-entity_recognition-v1"). Downloading the pinned snapshot and
        # loading from its local path pins this model's own weights and leaves the
        # encoder reference resolved exactly as it was for the committed run.
        source = params["model"]
        if params.get("revision"):
            from huggingface_hub import snapshot_download  # noqa: PLC0415

            source = snapshot_download(params["model"], revision=params["revision"])
        _MODEL = apply_precision(SpanMarkerModel.from_pretrained(source),
                                 params.get("precision"))
        _MODEL_KEY = key
    found = []
    for e in _MODEL.predict(text):
        label = str(e.get("label", ""))
        coarse = label.split("-", 1)[0] if params.get("coarsen", True) else label
        found.append({"text": e.get("span", ""), "type": coarse})
    return Result(output=json.dumps(found), cost_usd=0.0, meta={"predicted": found})


def _litellm(text: str, params: Dict[str, Any]) -> Result:
    client, route = gateway.client(params)

    extra_body = gateway.extra_body(params, route)

    max_tokens = int(params.get("max_tokens", 600))
    resp = client.chat.completions.create(
        model=route["model"],
        temperature=float(params.get("temperature", 0.0)),
        max_tokens=max_tokens,
        messages=[{"role": "user", "content": _prompt(params) + "\n\n" + text}],
        **({"extra_body": extra_body} if extra_body else {}),
    )
    usage = getattr(resp, "usage", None)
    ti = getattr(usage, "prompt_tokens", None)
    to = getattr(usage, "completion_tokens", None)
    finish = getattr(resp.choices[0], "finish_reason", None)
    truncated = finish == "length" or (to is not None and to >= max_tokens * 0.98)
    reasoning_tokens = _reasoning_tokens(usage)
    raw = (resp.choices[0].message.content or "").strip()

    return Result(
        output=raw,
        tokens_in=ti,
        tokens_out=to,
        cost_usd=_billed(usage) if _billed(usage) is not None else _price(params, ti, to),
        extra={
            "truncated": 1.0 if truncated else 0.0,
            **({"reasoning_tokens": float(reasoning_tokens)}
               if reasoning_tokens is not None else {}),
        },
        meta={
            "predicted": _parse_entities(raw),
            "usage": _as_dict(usage),
            "finish_reason": finish,
            "response_model": getattr(resp, "model", None),
            "provider": (getattr(resp, "provider", None)
                         or (getattr(resp, "model_extra", None) or {}).get("provider")),
        },
    )


def _as_dict(obj: Any) -> Any:
    if obj is None:
        return None
    for attr in ("model_dump", "to_dict", "dict"):
        fn = getattr(obj, attr, None)
        if callable(fn):
            try:
                return fn()
            except Exception:  # noqa: BLE001
                pass
    if isinstance(obj, dict):
        return obj
    try:
        return dict(vars(obj))
    except Exception:  # noqa: BLE001
        return str(obj)


def _reasoning_tokens(usage: Any) -> Optional[int]:
    d = _as_dict(usage)
    if not isinstance(d, dict):
        return None
    details = d.get("completion_tokens_details") or d.get("output_tokens_details") or {}
    if not isinstance(details, dict):
        details = _as_dict(details) if details else {}
    if isinstance(details, dict):
        for k in ("reasoning_tokens", "reasoning", "thinking_tokens"):
            if isinstance(details.get(k), int):
                return details[k]
    return None


def _billed(usage: Any) -> Optional[float]:
    """What the PROVIDER says this call cost, or None if it did not say.

    WHY THIS OUTRANKS THE PRICE TABLE. `usd_per_mtok_in/out` is one price per model
    ALIAS, and an alias is not a price: OpenRouter routes each request to one of several
    upstream providers -- a single run here recorded Novita 262 times, Parasail 9,
    DeepInfra 6, Nebius 3 -- and they charge differently. The effective price is a
    routing-dependent mixture no config can state in advance.

    Measured across the four examples in this repo, the table was wrong by 0.67x to 3.21x
    PER ARM, in both directions, and it reordered arms by cost: on few_nerd_280 `glm_s` is
    2nd-cheapest by the table and 9th by what was billed, and the cheapest-to-dearest span
    is 155x by the table against 90x billed.

    So: bill what was billed, and fall back to the table only when the provider is silent.
    """
    d = usage if isinstance(usage, dict) else (
        usage.model_dump() if hasattr(usage, "model_dump") else None)
    if not isinstance(d, dict):
        return None
    c = d.get("cost")
    if c is None:
        c = (d.get("cost_details") or {}).get("upstream_inference_cost")
    try:
        return round(float(c), 10) if c is not None else None
    except (TypeError, ValueError):
        return None


def _price(params: Dict[str, Any], tin: Optional[int], tout: Optional[int]) -> Optional[float]:
    pin, pout = params.get("usd_per_mtok_in"), params.get("usd_per_mtok_out")
    if pin is None or pout is None or tin is None or tout is None:
        return None
    return round(tin / 1e6 * float(pin) + tout / 1e6 * float(pout), 8)


PROVIDERS = {
    "capitalized": _capitalized,
    "gliner": _gliner,
    "litellm": _litellm,
    "nothing": _nothing,
    "span_marker": _span_marker,
}


def call_system(text: str, params: Dict[str, Any]) -> Result:
    provider = params.get("provider", "litellm")
    fn = PROVIDERS.get(provider)
    if fn is None:
        raise SystemExit(f"unknown provider {provider!r} — expected one of {sorted(PROVIDERS)}")
    started = time.perf_counter()
    result = fn(text, params)
    if result.latency_ms is None:
        result.latency_ms = round((time.perf_counter() - started) * 1000, 3)
    return result


def warmup(params: Dict[str, Any]) -> None:
    """Load weights / prove the endpoint answers, before anything is timed or paid for."""
    provider = params.get("provider", "litellm")
    if provider in ("gliner", "span_marker"):
        PROVIDERS[provider]("Warm up in New York.", params)
    elif provider == "litellm":
        _litellm("Warm up.", {**params, "max_tokens": 16})
    # `capitalized` and `nothing` have nothing to warm. An `else` here would send a PAID
    # request on behalf of an arm that cannot cost anything.
    score("[]", "[]", "a source text")


def score(output: str, reference: Optional[str], source: Optional[str] = None) -> Dict[str, float]:
    """Set F1 against the gold entities, typed and untyped.

    The output is re-parsed here rather than taken from `meta`, so `make run-rescore` can
    recompute every number from the stored text after a scorer change -- the same
    property the summarisation example relies on.
    """
    predicted = _parse_entities(output)
    # `parsed` is passed THROUGH to the scorer, not just reported beside it. An output
    # that could not be read is not an empty set: see AN UNREADABLE ANSWER in
    # `_shared/extraction.py`, where letting the two look alike paid glm_l a free 1.0 on
    # every unreadable item whose gold happened to be empty.
    out: Dict[str, float] = {"parsed": 0.0 if predicted is None else 1.0}
    out.update(score_sets(predicted or [], reference, parsed=predicted is not None))
    return out


def reparse_meta(output: str) -> Dict[str, Any]:
    """The parser-derived parts of `_meta`, recomputed from the stored text.

    `_meta.predicted` is the entity list the parser extracted. `rescore.py` carried the
    whole `_meta` blob verbatim -- its rule is "carry only things that describe the
    call", and `_meta` starts with an underscore, so it was treated as call description
    throughout. `predicted` is not: it is the PARSER'S OUTPUT, and after a parser fix a
    rescored run carried new scores beside the old parse.

    `extraction_report.py` reads exactly that field and recomputes from it, so §3.6's
    consensus analysis and the annotation-bound table were computed on pre-fix parses
    for the four arms the round-4 fix moved -- `glm_l` showed 0.5269 where its own run
    says 0.5662. Found while folding in `fn_mistral_l`; it is the fifth instance of a
    correction reaching the reports and not the thing that generates them.

    Returning this from the adapter rather than exposing the parser keeps the contract
    one-way: the adapter says what its stored `_meta` should now contain, and `rescore`
    does not need to know what a parse looks like.
    """
    return {"predicted": _parse_entities(output)}


def scorer_id() -> Dict[str, str]:
    """The hashes that identify the SCORING RULE, with no params and no network.

    `fingerprint()` already carries these, but it needs an arm's params and can reach the
    HuggingFace Hub, so `rescore.py` cannot call it. Without this, a rescored run's only
    statement about its scorer is the adapter FILE's sha256 -- and the scoring rule lives
    in `_shared/extraction.py`, which that hash does not cover. The bug this fix exists
    for was exactly an extraction.py-only change: the adapter file would have looked
    untouched across it.
    """
    return {
        "scorer_sha256": scorer_sha256(),
        "normalizer_sha256": normalizer_sha256(),
        "parser_sha256": _parser_sha256(),
    }


def prompts(params: Dict[str, Any]) -> Dict[str, str]:
    """The prompt a call sends, by name (`<example>/<prompt file>`), the text this adapter's fingerprint hashes as
    `prompt_sha256`: the harness records it as a prompt version of the run (RFC-032 step 4b)."""
    return {f"{HERE.name}/{Path(str(params.get('prompt_file') or 'prompt.txt')).stem}": _prompt(params)}


def fingerprint(params: Dict[str, Any]) -> Dict[str, Any]:
    """What this arm's system under test IS.

    `normalizer_sha256` and `parser_sha256` are on EVERY arm, including local ones that
    never touch the JSON parser. A set-matcher has strictly more room to move a score than
    a label parser did, and the label parser turned out to be worth 8.6 accuracy points in
    the classification example -- so both are recorded from the start rather than after
    the surprise.
    """
    provider = params.get("provider", "litellm")
    common = {
        "provider": provider,
        "labels": list(LABELS),
        "normalizer_sha256": normalizer_sha256(),
        # The whole scoring rule, not just the string normaliser. `normalizer_sha256` is
        # kept beside it for continuity with the runs that carry only that one.
        "scorer_sha256": scorer_sha256(),
        "parser_sha256": _parser_sha256(),
    }

    if provider in ("gliner", "span_marker"):
        sys.path.insert(0, str(HERE.parent / "_shared"))
        from hf_identity import hf_model_fingerprint  # noqa: PLC0415

        out = hf_model_fingerprint(
            params["model"],
            revision=params.get("revision"),
            device=str(params.get("device", "cpu")),
            precision=str(params.get("precision", "fp32")),
            loaded_model=_MODEL if _MODEL_KEY == (provider, params.get("model")) else None,
        )
        if provider == "gliner":
            # The threshold IS this arm's decision boundary: move it and precision and
            # recall trade against each other. As much part of the system as a prompt.
            out["threshold"] = params.get("threshold", 0.5)
        else:
            out["coarsen"] = params.get("coarsen", True)
        out.update(common)
        return out

    if provider in ("capitalized", "nothing"):
        return {"id": provider,
                "rules_sha256": code_digest(_capitalized, consts={"_CAP_STOP": _CAP_STOP, "_CAP_RUN": _CAP_RUN})
                if provider == "capitalized" else None,
                "label": params.get("label"), **common}

    alias = params.get("model")
    upstream, id_source = gateway.resolve_upstream(alias)
    return {
        "id": upstream or alias,
        "alias": alias,
        "id_source": id_source,
        "endpoint": gateway.endpoint(),
        "temperature": params.get("temperature"),
        "prompt_sha256": _prompt_sha256(params),
        "reasoning": params.get("reasoning"),
        "max_tokens": params.get("max_tokens"),
        **common,
    }
