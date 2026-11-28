"""Jev (TypeSafe System One) via OpenRouter. Never on the safety path.

OpenRouter Decisions API: POST https://openrouter.ai/api/alpha/decisions
Model: ~typesafe/jev-latest (alias) or typesafe/jev-1.13
Disabled unless an API key exists (OPENROUTER_API_KEY / TYPESAFE_API_KEY).
"""

from __future__ import print_function

import json
import logging
import os
import re
import time

try:
    from urllib.error import HTTPError, URLError
    from urllib.request import Request, urlopen
except ImportError:
    Request = None
    urlopen = None
    HTTPError = URLError = Exception

log = logging.getLogger("jetbot.typesafe")

DEFAULT_API_URL = "https://openrouter.ai/api/alpha/decisions"
DEFAULT_MODEL = "~typesafe/jev-latest"


def _http_json(method, url, headers, body=None, timeout=8):
    if Request is None or urlopen is None:
        raise RuntimeError("urllib missing")
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
    req = Request(url, data=data, headers=headers)
    req.get_method = lambda: method
    try:
        resp = urlopen(req, timeout=timeout)
        raw = resp.read()
        code = getattr(resp, "code", 200)
    except HTTPError as exc:
        raw = exc.read() if hasattr(exc, "read") else b""
        code = getattr(exc, "code", 0)
        text = raw.decode("utf-8", "replace") if raw else str(exc)
        raise RuntimeError("http %s: %s" % (code, text[:300]))
    except URLError as exc:
        raise RuntimeError(str(exc.reason if hasattr(exc, "reason") else exc))
    text = raw.decode("utf-8", "replace") if raw else ""
    if code >= 400:
        raise RuntimeError("http %s: %s" % (code, text[:300]))
    if not text:
        return {}
    return json.loads(text)


class TypeSafeClient(object):
    def __init__(self, cfg):
        ts = cfg.get("typesafe", {})
        self.provider = ts.get("provider", "openai_compat")
        self.max_tokens = int(ts.get("max_tokens",160))
        self.api_url = ts.get("api_url") or ("http://127.0.0.1:8777/v1" if self.provider == "openai_compat" else DEFAULT_API_URL)
        self.model = ts.get("model") or ("h2o-lightning-4b" if self.provider == "openai_compat" else DEFAULT_MODEL)
        self.timeout = float(ts.get("timeout_s", 8))
        self.api_key = (
            ts.get("api_key")
            or os.environ.get("OPENROUTER_API_KEY")
            or os.environ.get("TYPESAFE_API_KEY")
            or ""
        )
        enabled = bool(ts.get("enabled"))
        if self.api_key and "enabled" not in ts:
            enabled = True
        self.enabled = enabled
        self.last_error = None
        self.ok = False
        self.last_model = None
        self.tracer = None
        self.last_request = None
        self.last_response = None

    def _headers(self):
        return {
            "Authorization": "Bearer " + self.api_key,
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/mankhoitran/Command_Your_JetBot",
            "X-OpenRouter-Title": "Command Your JetBot",
        }

    def health(self):
        if not self.enabled or (not self.api_key and self.provider != "openai_compat"):
            return False, "disabled"
        if self.provider == "openai_compat":
            return self._local_health()
        try:
            data = _http_json(
                "GET",
                "https://openrouter.ai/api/v1/key",
                self._headers(),
                timeout=min(self.timeout, 6),
            )
            info = data.get("data") or data
            self.ok = True
            self.last_error = None
            label = str(info.get("label") or info.get("name") or "ok")
            if label.startswith("sk-"):
                label = "key-ok"
            return True, "openrouter %s" % label
        except Exception as exc:
            self.ok = False
            self.last_error = str(exc)
            return False, self.last_error

    def classify_intent(self, text):
        """Typed intent. Fail-open to None so the Agent can fall back to LLM."""
        if self.provider == "openai_compat":
            plan = self.decide(text)
            if not plan or len(plan['steps']) != 1: return None
            return dict(intent=plan['steps'][0]['act'], confidence=1., needs_confirm=float(plan['needs_confirm']))
        if not self.enabled or not self.api_key:
            return None
        body = {
            "model": self.model,
            "state": {"utterance": text},
            "questions": {
                "intent": {
                    "type": "choice",
                    "instructions": "What should the JetBot do?",
                    "criteria": {
                        "stop": "Halt immediately",
                        "forward": "Drive forward a bit",
                        "left": "Turn left",
                        "right": "Turn right",
                        "backward": "Back up",
                        "scan": "Look around / inspect the room",
                        "explore": "Wander while avoiding obstacles",
                        "follow": "Follow a person or object",
                        "status": "Report current state",
                        "unknown": "Not a robot command or too ambiguous",
                    },
                },
                "needs_confirm": {
                    "type": "noul",
                    "instructions": "Is this command ambiguous or unsafe enough to ask the human first?",
                    "criteria": {
                        "true": "Ambiguous, unsafe, or should be confirmed before moving.",
                        "false": "Clear, safe command the robot can act on.",
                    },
                },
            },
        }
        self.last_request = body
        t0 = time.time()
        try:
            data = _http_json("POST", self.api_url, self._headers(), body, timeout=self.timeout)
            answers = data.get("answers") or {}
            intent = answers.get("intent") or {}
            noul = answers.get("needs_confirm") or {}
            self.ok = True
            self.last_error = None
            self.last_model = data.get("model")
            result = {
                "intent": intent.get("choice"),
                "confidence": float(intent.get("confidence") or 0.0),
                "probabilities": intent.get("probabilities") or {},
                "needs_confirm": float(noul.get("noul") or 0.0),
                "model": data.get("model") or self.model,
            }
            self.last_response = result
            if self.tracer is not None:
                self.tracer.step(
                    "typesafe", result.get("model") or self.model,
                    input={"text": text}, output=result, ok=True,
                    model=result.get("model"), latency_s=time.time() - t0,
                )
            return result
        except Exception as exc:
            self.ok = False
            self.last_error = str(exc)
            self.last_response = str(exc)
            log.warning("Jev/OpenRouter unavailable: %s", exc)
            if self.tracer is not None:
                self.tracer.step(
                    "typesafe", self.model, input={"text": text},
                    ok=False, error=str(exc), model=self.model,
                    latency_s=time.time() - t0,
                )
            return None


    def _local_health(self):
        from urllib.parse import urlsplit
        origin = urlsplit(self.api_url)
        last = None
        for url in (origin.scheme+'://'+origin.netloc+'/health', self.api_url.rstrip('/')+'/models'):
            try:
                _http_json('GET',url,self._headers(),timeout=min(3.,self.timeout))
                self.ok, self.last_error = True, None
                return True, 'ok (%s)' % self.model
            except Exception as exc: last = str(exc)
        self.ok, self.last_error = False, last
        return False, last

    def decide(self, text, world_compact=None, remaining_steps=None):
        if not self.enabled: return None
        if self.provider != 'openai_compat':
            intent = self.classify_intent(text)
            if not intent or intent.get('intent') in (None,'unknown'): return None
            return dict(say='',kind='status' if intent['intent']=='status' else 'action',
                        needs_confirm=intent.get('needs_confirm',0)>=.7,steps=[{'act':intent['intent']}])
        from .sequencer import validate_steps
        from .vn_normalizer import analyze_utterance
        # Explicit correction markers discard the earlier clause before model inference.
        # Still require a valid Decision response; a mismatched response fails closed.
        parts = re.split(r'\bà\s+không\b', text, flags=re.IGNORECASE)
        routed_text = parts[-1].strip() if len(parts) > 1 else text
        expected = analyze_utterance(routed_text)
        prohibited = None
        if len(parts) == 1 and re.match(r'^\s*(?:đừng|chớ|không)\s+', text, re.IGNORECASE):
            unnegated = re.sub(r'^\s*(?:đừng|chớ|không)\s+', '', text, flags=re.IGNORECASE)
            blocked = analyze_utterance(unnegated)
            if blocked['offline_complete']:
                prohibited = set(step['act'] for step in blocked['offline_steps'])
        schema = {'type':'object','additionalProperties':False,
                  'required':['say','kind','needs_confirm','steps'],
                  'properties':{'say':{'type':'string'},'kind':{'type':'string','enum':['action','status','open_qa','none']},
                  'needs_confirm':{'type':'boolean'},'steps':{'type':'array','maxItems':6,'items':{
                  'type':'object','additionalProperties':False,'required':['act'],'properties':{
                  'act':{'type':'string','enum':['stop','forward','backward','left','right','explore','scan','go_to','follow','inspect','forward_until_obstacle','search_object','status','none']},
                  'duration':{'type':'number'},'target':{'type':'string'},'stop_m':{'type':'number'}}}}}}
        prompt = """You are the Decision Router for a wheeled JetBot with fixed front camera.
Translate Vietnamese/English commands faithfully into JSON. Do not invent actions.
Output fields: say (same language, short), kind (action/status/open_qa/none), needs_confirm (boolean), steps (ordered list).
Actions and required arguments:
stop, scan, status, none: no arguments.
forward, backward, left, right, explore: duration in seconds, 0.2..4.
go_to, follow, inspect, search_object: target in English (person/chair/bottle/cup/dog/door/table).
forward_until_obstacle: duration 1..4, stop_m 0.25..0.8; ONLY when user explicitly says until an obstacle.
Preserve explicit durations: hai giây=2, một giây rưỡi=1.5. Default forward=1, left/right/backward=0.6.
Negated actions MUST NOT execute. A pure prohibition has kind none and steps [].
Self-correction 'A à không B' means discard A, execute ONLY B. The word không in this correction does NOT negate B.
General questions: kind open_qa, steps []. State requests: kind status, steps [].
Object nouns: ghế=chair, chai=bottle, người=person, bàn=table, cửa=door.
For 'tìm X' use search_object with target X. If commanded go_to an invisible object, insert scan before go_to.
For obstacle recovery requests only: world.free_side is the open escape side.
If free_side is left or right, output backward(duration=0.5) then that side(duration=0.6).
If free_side is center, output stop. Never turn toward the opposite side.
Return ONLY the bypass steps; do not append remaining_steps, which the executor retains.
Motion lock is enforced by executor; preserve the requested plan even when motion_locked=true.
Use at most 6 steps. Action kind requires at least one step. Return JSON only.
Examples:
đừng rẽ trái -> {"say":"Đã hủy","kind":"none","needs_confirm":false,"steps":[]}
đi thẳng à không rẽ phải đi -> {"say":"Rẽ phải","kind":"action","needs_confirm":false,"steps":[{"act":"right","duration":0.6}]}
đi thẳng 2 giây rồi rẽ trái -> {"say":"Tiến rồi rẽ trái","kind":"action","needs_confirm":false,"steps":[{"act":"forward","duration":2},{"act":"left","duration":0.6}]}
quét phòng rồi đi tới ghế -> {"say":"Quét rồi tới ghế","kind":"action","needs_confirm":false,"steps":[{"act":"scan"},{"act":"go_to","target":"chair"}]}
tìm cái chai -> {"say":"Tìm chai","kind":"action","needs_confirm":false,"steps":[{"act":"search_object","target":"bottle"}]}
"""
        body = dict(model=self.model,temperature=0.,max_tokens=self.max_tokens,
                    chat_template_kwargs={"enable_thinking": False},
                    messages=[dict(role='system',content=prompt),dict(role='user',content=json.dumps(
                    dict(utterance=routed_text,world=world_compact or {},remaining_steps=remaining_steps or []),ensure_ascii=False))],
                    response_format=dict(type='json_schema',json_schema=dict(name='jetbot_decision',strict=True,schema=schema)))
        self.last_request = body
        started = time.time()
        result = None
        try:
            try:
                data = _http_json('POST',self.api_url.rstrip('/')+'/chat/completions',self._headers(),body,timeout=self.timeout)
            except RuntimeError as exc:
                if not str(exc).startswith('http 400:'): raise
                body['response_format'] = {'type':'json_object'}
                data = _http_json('POST',self.api_url.rstrip('/')+'/chat/completions',self._headers(),body,timeout=self.timeout)
            content = data['choices'][0]['message']['content']
            start, end = content.find('{'), content.rfind('}')
            result = json.loads(content[start:end+1])
            if result.get('kind') not in ('action','status','open_qa','none') or type(result.get('needs_confirm')) is not bool:
                raise ValueError('invalid decision contract')
            result['steps'] = validate_steps(result.get('steps'))
            if len(parts) > 1 and expected['offline_complete'] and result['steps'] != expected['offline_steps']:
                raise ValueError('decision contradicts explicit self-correction')
            if prohibited and any(step['act'] in prohibited for step in result['steps']):
                raise ValueError('decision executes a prohibited action')
            if result['kind'] == 'action' and not result['steps']:
                raise ValueError('action decision has no steps')
            if result['kind'] != 'action' and any(s['act'] not in ('none','status') for s in result['steps']):
                raise ValueError('non-action decision contains motion')
            result['say'] = str(result.get('say') or '')[:100]
            self.ok, self.last_error, self.last_model = True, None, data.get('model') or self.model
            self.last_response = result
            return result
        except Exception as exc:
            self.ok, self.last_error = False, str(exc)
            self.last_response = str(exc)
            return None
        finally:
            self.last_latency_s = time.time()-started
            if self.tracer:
                self.tracer.step('typesafe', self.model,input={'text':text},output=result,ok=self.ok,
                                 error=self.last_error,model=self.model,latency_s=self.last_latency_s)


def build_compact_world(world, safety):
    obs = world.obstacles_view().get('obstacles') or {}
    bins = obs.get('bins') or []
    if bins:
        # Bins are occupancy (1 = blocked), exactly as LocalPlanner interprets them.
        mid = len(bins) // 2
        left = 1.0 - sum(bins[:mid]) / max(1, mid)
        right = 1.0 - sum(bins[mid + 1:]) / max(1, len(bins) - mid - 1)
    else:
        left = float(obs.get('left_open') or 0)
        right = float(obs.get('right_open') or 0)
    return dict(motion_locked=not safety.allow_motion,estop=bool(safety.estop),blocked=bool(obs.get('blocked')),
                front_m=round(float(obs['front_m']),2) if obs.get('front_m') is not None else None,
                free_side='left' if left>right+.1 else ('right' if right>left+.1 else 'center'),
                visible_objects=sorted(set(str(o['class']) for o in world.objects_view().values() if o.get('class')))[:8])

DecisionClient = TypeSafeClient
