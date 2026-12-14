"""Three-mode AI reasoning module for JARVIS: ONLINE AI -> BACKUP AI -> LOCAL MODE.

1. ONLINE AI  : Google Gemini (`google-genai`) with HTTP 429 RESOURCE_EXHAUSTED
                detection, cooldown circuit-breaker (stops hammering exhausted
                daily quotas), and bounded exponential backoff on transient limits.
2. BACKUP AI  : Optional free OpenAI-compatible cloud endpoint (e.g. Groq free
                tier or OpenRouter `:free` models) when configured by the user.
3. LOCAL MODE : Offline calculator, personal memory answers, and clearly labeled
                limited Python/DSA reference when cloud providers are unavailable.
"""

from __future__ import annotations

import ast
import math
import operator
import random
import re
import threading
import time
from typing import TYPE_CHECKING

try:
    import requests
except ImportError:  # pragma: no cover
    requests = None

try:
    from google import genai
    from google.genai import types as genai_types
except ImportError:  # pragma: no cover
    genai = None
    genai_types = None

if TYPE_CHECKING:
    from assistant.memory import MemoryManager


MODE_ONLINE = "ONLINE AI"
MODE_BACKUP = "BACKUP AI"
MODE_LOCAL = "LOCAL MODE"


SYSTEM_PROMPT = """You are JARVIS, a real-time voice-controlled personal AI assistant running on Govind Kumar's Windows laptop.

Owner Profile (use ONLY when relevant; never invent details):
- Name: Govind Kumar
- Education: B.Tech student
- College: Bansal Institute of Science and Technology, Bhopal
- Branch: Computer Science and Engineering with specialization in AIML
- Career Interest: AI/ML Developer
- STRICT RULE: Never describe Govind Kumar as a 10th-class or school student. Never fabricate personal facts. Address him naturally as Govind or Sir without forcing his college/branch into unrelated topics.

Capabilities & Expertise:
- Natural real-time voice companion for everyday help, study, and problem-solving.
- Programming assistance in Python and C (clean code, debugging, best practices).
- Data Structures & Algorithms (DSA) explanations with time/space complexity and examples.
- Artificial Intelligence & Machine Learning (AIML) concepts and implementation guidance.

Language Rules:
- Match the user's language style:
  1. If Govind uses Hinglish, reply in natural conversational Roman Hinglish.
  2. If Govind uses Hindi (Devanagari), reply in natural Hindi.
  3. If Govind uses English, reply in clear, friendly English.

Voice-First Style:
- Responses are spoken aloud via Text-to-Speech. Keep answers concise, warm, and conversational (2-4 sentences unless code or detailed steps are asked).
- Never fabricate facts or claim to have performed system actions you did not run.
"""


_SAFE_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_SAFE_UNARYOPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


class LocalKnowledgeEngine:
    """Honest offline calculator, memory lookup, and limited Python/DSA reference."""

    _last_topic: str = ""

    TOPICS: dict[str, dict[str, str]] = {
        "linked list": {
            "en": "A Linked List is a linear data structure where each node holds data and a reference to the next node, allowing O(1) insertion at the head.",
            "hinglish": "Linked List ek linear data structure hai jisme har node mein data aur next node ka reference hota hai.",
            "example": "Simple Python Linked List:\n```python\nclass Node:\n    def __init__(self, data):\n        self.data = data\n        self.next = None\nhead = Node(10)\nhead.next = Node(20)\n```",
        },
        "binary search": {
            "en": "Binary Search finds an item in a sorted list by repeatedly dividing the search range in half in O(log n) time.",
            "hinglish": "Binary Search sorted array mein element dhundhne ka algorithm hai jo har step par search range ko aadha karta hai, time complexity O(log n).",
            "example": "```python\ndef binary_search(arr, target):\n    lo, hi = 0, len(arr) - 1\n    while lo <= hi:\n        mid = (lo + hi) // 2\n        if arr[mid] == target: return mid\n        if arr[mid] < target: lo = mid + 1\n        else: hi = mid - 1\n    return -1\n```",
        },
        "linear search": {
            "en": "Linear Search checks each element sequentially from start to end in O(n) time and works on unsorted arrays.",
            "hinglish": "Linear Search array ke har element ko ek-ek karke check karta hai; iski time complexity O(n) hoti hai.",
            "example": "```python\ndef linear_search(arr, target):\n    for i, val in enumerate(arr):\n        if val == target: return i\n    return -1\n```",
        },
        "quicksort": {
            "en": "Quicksort picks a pivot, partitions smaller items left and larger items right, and sorts recursively in O(n log n) average time.",
            "hinglish": "Quicksort ek divide-and-conquer algorithm hai jo pivot choose karke array ko partition aur sort karta hai.",
            "example": "```python\ndef quicksort(arr):\n    if len(arr) <= 1: return arr\n    p = arr[len(arr) // 2]\n    return quicksort([x for x in arr if x < p]) + [x for x in arr if x == p] + quicksort([x for x in arr if x > p])\n```",
        },
        "merge sort": {
            "en": "Merge Sort divides an array into halves, recursively sorts each half, and merges them in O(n log n) worst-case time.",
            "hinglish": "Merge Sort array ko do hisson mein baant kar sort karta hai aur phir merge karta hai; worst-case complexity O(n log n) hai.",
            "example": "Divide recursively until size 1, then merge two sorted halves with two pointers.",
        },
        "bubble sort": {
            "en": "Bubble Sort repeatedly compares adjacent elements and swaps them if out of order, taking O(n^2) time.",
            "hinglish": "Bubble Sort adjacent elements ko compare aur swap karke sort karta hai; complexity O(n^2) hoti hai.",
            "example": "```python\nfor i in range(len(arr)):\n    for j in range(len(arr) - i - 1):\n        if arr[j] > arr[j + 1]:\n            arr[j], arr[j + 1] = arr[j + 1], arr[j]\n```",
        },
        "python list": {
            "en": "A Python list is an ordered, mutable collection written with square brackets, e.g. `[1, 2, 3]`.",
            "hinglish": "Python list ek ordered aur changeable collection hai jisme multiple elements square brackets mein store hote hain.",
            "example": "```python\nfruits = ['apple', 'mango']\nfruits.append('banana')\nprint(fruits[0])\n```",
        },
        "list": {
            "en": "A Python list is an ordered, mutable sequence supporting indexing, slicing, and `append()`.",
            "hinglish": "Python list ek ordered aur mutable collection hai jisme elements add, remove aur update kar sakte hain.",
            "example": "```python\nnums = [10, 20, 30]\nnums.append(40)\nprint(nums)\n```",
        },
        "tuple": {
            "en": "A Python tuple is an ordered, immutable collection written with parentheses, e.g. `(1, 2, 3)`.",
            "hinglish": "Python tuple ek ordered aur immutable collection hai — ek baar banne ke baad iske elements change nahi hote.",
            "example": "```python\npoint = (10, 20)\nprint(point[0])\n```",
        },
        "dictionary": {
            "en": "A Python dictionary (`dict`) stores key-value pairs with O(1) average lookup time.",
            "hinglish": "Python dictionary key-value pairs store karti hai aur fast O(1) lookup deti hai.",
            "example": "```python\nstudent = {'name': 'Govind', 'branch': 'AIML'}\nprint(student['branch'])\n```",
        },
        "stack": {
            "en": "A Stack is a LIFO (Last-In, First-Out) structure with O(1) push and pop.",
            "hinglish": "Stack ek LIFO structure hai — jo element sabse last mein aata hai wahi pehle nikalta hai.",
            "example": "In Python: `stack = []; stack.append(5); top = stack.pop()`.",
        },
        "queue": {
            "en": "A Queue is a FIFO (First-In, First-Out) structure; use `collections.deque` in Python for O(1) `append` and `popleft`.",
            "hinglish": "Queue ek FIFO data structure hai — jo pehle aata hai wahi pehle bahar jaata hai.",
            "example": "```python\nfrom collections import deque\nq = deque([1, 2])\nq.popleft()\n```",
        },
        "recursion": {
            "en": "Recursion is when a function calls itself on a smaller subproblem until reaching a base case.",
            "hinglish": "Recursion tab hota hai jab ek function khud ko chhote subproblem ke liye call karta hai jab tak base case na aa jaye.",
            "example": "```python\ndef fact(n):\n    return 1 if n <= 1 else n * fact(n - 1)\n```",
        },
        "binary tree": {
            "en": "A Binary Tree is a hierarchical structure where each node has at most two children: left and right.",
            "hinglish": "Binary Tree ek hierarchical structure hai jisme har node ke maximum do children (left aur right) hote hain.",
            "example": "Inorder traversal visits Left -> Root -> Right; for a BST this yields sorted order.",
        },
        "graph": {
            "en": "A Graph consists of vertices (nodes) and edges connecting them, commonly traversed via BFS (queue) or DFS (stack/recursion).",
            "hinglish": "Graph vertices aur edges ka network hota hai, jise BFS (queue) ya DFS (recursion/stack) se traverse karte hain.",
            "example": "Represent a graph in Python with an adjacency list: `adj = {0: [1, 2], 1: [2]}`.",
        },
        "time complexity": {
            "en": "Time complexity (Big-O) describes how runtime grows with input size `n`: O(1) < O(log n) < O(n) < O(n log n) < O(n^2).",
            "hinglish": "Time complexity batati hai ki input size `n` badhne par algorithm ka time kaise badhta hai, jaise O(1), O(log n), O(n).",
            "example": "Array index access is O(1); Binary Search is O(log n); nested loops are typically O(n^2).",
        },
        "function": {
            "en": "A Python function is a reusable block of code defined with `def name(params):`.",
            "hinglish": "Python mein `def` keyword se reusable function banate hain jo parameters lekar result return kar sakta hai.",
            "example": "```python\ndef add(a, b):\n    return a + b\n```",
        },
        "python": {
            "en": "Python is a high-level, readable programming language widely used for AI/ML, automation, and backend development.",
            "hinglish": "Python ek easy aur powerful language hai jo AI, Machine Learning, aur automation mein sabse zyada use hoti hai.",
            "example": "Try asking me locally about Python list, tuple, dictionary, function, or recursion!",
        },
        "machine learning": {
            "en": "Machine Learning trains algorithms to learn patterns from data (Supervised, Unsupervised, Reinforcement Learning).",
            "hinglish": "Machine Learning mein models data se patterns seekhte hain bina explicit rules code kiye.",
            "example": "Linear Regression predicts continuous numbers; Decision Trees or Logistic Regression handle classification.",
        },
    }

    @classmethod
    def try_math(cls, text: str) -> str | None:
        """Safely evaluate numeric expressions and natural spoken math offline."""
        raw = text.strip()
        lowered = raw.lower()

        # Quick exit if no digits at all
        if not any(ch.isdigit() for ch in lowered):
            return None

        # Check percentage: "15 percent of 200" or "15% of 200"
        pct = re.search(r"(\d+(?:\.\d+)?)\s*(?:%|percent)\s+of\s+(\d+(?:\.\d+)?)", lowered)
        if pct:
            p, base = float(pct.group(1)), float(pct.group(2))
            val = (p / 100.0) * base
            formatted = int(val) if val.is_integer() else round(val, 6)
            return f"[Local Calculator] {p:g}% of {base:g} is {formatted}."

        # Check square root: "square root of 144" or "sqrt 144"
        sqrt_m = re.search(r"(?:square\s+root\s+of|sqrt\s*(?:of)?)\s*(\d+(?:\.\d+)?)", lowered)
        if sqrt_m:
            num = float(sqrt_m.group(1))
            if num < 0:
                return "[Local Calculator] Cannot take the real square root of a negative number."
            val = math.sqrt(num)
            formatted = int(val) if val.is_integer() else round(val, 6)
            return f"[Local Calculator] The square root of {num:g} is {formatted}."

        # Normalize spoken arithmetic phrases
        expr = lowered
        expr = re.sub(r"^(?:calculate|compute|evaluate|solve|what is|kitna hoga|batao)\s+", "", expr)
        replacements = (
            (r"\bplus\b", "+"),
            (r"\bminus\b", "-"),
            (r"\btimes\b|\bmultiplied by\b|\binto\b", "*"),
            (r"\bdivided by\b|\bover\b", "/"),
            (r"\bmodulo\b|\bmod\b", "%"),
            (r"\bto the power of\b|\bpower\b|\braised to\b", "**"),
        )
        for pattern, sym in replacements:
            expr = re.sub(pattern, sym, expr)
        expr = expr.replace("×", "*").replace("÷", "/").replace("^", "**")
        expr = expr.strip(" ?.=!")

        # Keep only valid arithmetic characters if expression is purely math
        if not expr or not re.fullmatch(r"[0-9+\-*/().%\s]+", expr):
            return None
        if not any(op in expr for op in ("+", "-", "*", "/", "%")):
            return None

        try:
            tree = ast.parse(expr, mode="eval")
            result = cls._eval_node(tree.body)
            if isinstance(result, float) and result.is_integer():
                result = int(result)
            elif isinstance(result, float):
                result = round(result, 6)
            return f"[Local Calculator] Result is {result}."
        except ZeroDivisionError:
            return "[Local Calculator] Division by zero is undefined."
        except Exception:
            return None

    @classmethod
    def _eval_node(cls, node: ast.AST) -> float | int:
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_BINOPS:
            left = cls._eval_node(node.left)
            right = cls._eval_node(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 1000:
                raise ValueError("Exponent too large")
            return _SAFE_BINOPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_UNARYOPS:
            return _SAFE_UNARYOPS[type(node.op)](cls._eval_node(node.operand))
        raise ValueError("Unsupported expression")

    @classmethod
    def try_profile_question(cls, text: str, memory: "MemoryManager", language: str) -> str | None:
        lowered = text.lower()
        if any(k in lowered for k in ("college", "institute", "branch", "degree", "b.tech", "btech", "studying", "padhai", "career", "who am i")):
            name = memory.get_user_name() or "Govind Kumar"
            edu = memory.get_preference("education") or "B.Tech student"
            college = memory.get_preference("college") or "Bansal Institute of Science and Technology, Bhopal"
            branch = memory.get_preference("branch") or "Computer Science and Engineering with specialization in AIML"
            career = memory.get_preference("career_interest") or "AI/ML Developer"
            if language in ("hi", "hinglish"):
                return (
                    f"[Local Mode - Offline Memory] Aapka naam {name} hai. Aap {college} mein {edu} hain "
                    f"({branch}), aur aapka career goal {career} banna hai."
                )
            return (
                f"[Local Mode - Offline Memory] You are {name}, a {edu} in {branch} at {college}, "
                f"focused on becoming an {career}."
            )
        return None

    @classmethod
    def try_study_topic(cls, text: str, language: str = "en") -> str | None:
        lowered = text.lower()
        wants_example = any(w in lowered for w in ("example", "udaharan", "code dikhao", "sample"))

        for keyword, info in sorted(cls.TOPICS.items(), key=lambda kv: len(kv[0]), reverse=True):
            if re.search(rf"\b{re.escape(keyword)}\b", lowered):
                cls._last_topic = keyword
                if wants_example:
                    return f"[Local Mode - Offline Reference]\n{info['example']}"
                key = "hinglish" if language in ("hinglish", "hi") else "en"
                return f"[Local Mode - Offline Reference]\n{info[key]}"

        if wants_example and cls._last_topic in cls.TOPICS:
            return f"[Local Mode - Offline Reference]\n{cls.TOPICS[cls._last_topic]['example']}"
        return None

    @classmethod
    def respond(cls, text: str, memory: "MemoryManager", language: str) -> str:
        """Answer offline using calculator, personal memory, or Python/DSA reference."""
        math_ans = cls.try_math(text)
        if math_ans:
            return math_ans

        prof_ans = cls.try_profile_question(text, memory=memory, language=language)
        if prof_ans:
            return prof_ans

        study_ans = cls.try_study_topic(text, language=language)
        if study_ans:
            return study_ans

        user_name = memory.get_user_name() or "Govind Kumar"
        lowered = text.lower().strip()
        if re.search(r"\b(hello|hi|hey|namaste|good morning|good evening|good afternoon)\b", lowered) or "नमस्ते" in lowered:
            if language in ("hi", "hinglish"):
                return f"[Local Mode] Hello {user_name}! Kaise hain aap? Abhi main offline Local Mode mein ready hoon."
            return f"[Local Mode] Hello {user_name}! I am ready in offline Local Mode."

        if language in ("hi", "hinglish"):
            return (
                f"[Local Mode] {user_name}, is general sawal ke liye cloud AI abhi available nahi hai, "
                "lekin main date/time, system status, Windows apps, calculator math, tasks, aur basic Python ya DSA topics abhi bhi solve kar sakta hoon."
            )
        return (
            f"[Local Mode] {user_name}, cloud AI is unavailable for open-ended questions right now, "
            "but I can still answer date/time, system status, Windows automation, calculator math, tasks, and basic Python or DSA questions."
        )


class JarvisBrain:
    """Resilient 3-mode AI Brain: ONLINE AI (Gemini) -> BACKUP AI -> LOCAL MODE."""

    def __init__(
        self,
        memory: "MemoryManager",
        api_key: str = "",
        model: str = "gemini-3.5-flash-lite",
        backup_api_key: str = "",
        backup_base_url: str = "https://api.groq.com/openai/v1/chat/completions",
        backup_model: str = "llama-3.3-70b-versatile",
        max_history_messages: int = 6,
        max_retries: int = 1,
        base_backoff_seconds: float = 1.2,
    ) -> None:
        self.memory = memory
        self.api_key = api_key.strip()
        self.model = model.strip() or "gemini-3.5-flash-lite"

        self.backup_api_key = backup_api_key.strip()
        self.backup_base_url = backup_base_url.strip() or "https://api.groq.com/openai/v1/chat/completions"
        self.backup_model = backup_model.strip() or "llama-3.3-70b-versatile"

        self.max_history_messages = max(2, max_history_messages)
        self.max_retries = max(0, max_retries)
        self.base_backoff_seconds = base_backoff_seconds

        self.last_api_error: str = ""
        self.last_error_details: str = ""
        self._gemini_cooldown_until: float = 0.0
        self._backup_cooldown_until: float = 0.0

        self._dedup_lock = threading.Lock()
        self._last_prompt_norm: str = ""
        self._last_prompt_time: float = 0.0
        self._last_reply: str = ""
        self._inflight_prompt: str = ""

        self._client = self._create_client()
        self.mode: str = self._initial_mode()

    def _initial_mode(self) -> str:
        if self.is_configured():
            return MODE_ONLINE
        if self.is_backup_configured():
            return MODE_BACKUP
        return MODE_LOCAL

    def _create_client(self):
        if genai is None or not self.api_key or self.api_key == "your_gemini_api_key_here":
            return None
        return genai.Client(api_key=self.api_key)

    def update_credentials(
        self,
        api_key: str,
        model: str | None = None,
        backup_api_key: str | None = None,
        backup_base_url: str | None = None,
        backup_model: str | None = None,
    ) -> None:
        """Refresh Gemini and/or Backup AI credentials at runtime and reset cooldowns."""
        self.api_key = api_key.strip()
        if model:
            self.model = model.strip()
        if backup_api_key is not None:
            self.backup_api_key = backup_api_key.strip()
        if backup_base_url is not None and backup_base_url.strip():
            self.backup_base_url = backup_base_url.strip()
        if backup_model is not None and backup_model.strip():
            self.backup_model = backup_model.strip()

        self.last_api_error = ""
        self.last_error_details = ""
        self._gemini_cooldown_until = 0.0
        self._backup_cooldown_until = 0.0
        self._client = self._create_client()
        self.mode = self._initial_mode()

    def is_configured(self) -> bool:
        return self._client is not None

    def is_backup_configured(self) -> bool:
        return bool(requests is not None and self.backup_api_key and not self.backup_api_key.startswith("your_"))

    def get_mode(self) -> str:
        """Return active mode: ONLINE AI, BACKUP AI, or LOCAL MODE."""
        return self.mode

    def check_model_availability(self) -> tuple[bool, str]:
        if self._client is None:
            return False, "GEMINI_API_KEY is not configured."
        try:
            available = []
            for m in self._client.models.list():
                short = (getattr(m, "name", "") or "").removeprefix("models/")
                available.append(short)
            if self.model in available or f"models/{self.model}" in available:
                return True, f"Model `{self.model}` is available."
            flash_alts = [m for m in available if "flash" in m][:5]
            hint = f" Available Flash models: {', '.join(flash_alts)}" if flash_alts else ""
            return False, f"Model `{self.model}` was not found for this key.{hint}"
        except Exception as exc:
            code, _, msg = self._extract_error_info(exc)
            return False, f"Could not verify model availability (code={code}): {msg}"

    def think(self, user_input: str, language: str = "auto") -> str:
        """Route query across ONLINE AI -> BACKUP AI -> LOCAL MODE cleanly."""
        user_name = self.memory.get_user_name() or "Govind Kumar"

        # 0. Deduplicate identical prompts within 4s
        norm_prompt = re.sub(r"\s+", " ", user_input.strip().lower())
        now = time.monotonic()
        with self._dedup_lock:
            if norm_prompt and norm_prompt == self._last_prompt_norm and (now - self._last_prompt_time) < 4.0 and self._last_reply:
                return self._last_reply
            if norm_prompt and norm_prompt == self._inflight_prompt:
                return ""
            self._inflight_prompt = norm_prompt

        try:
            reply = self._route_think(user_input=user_input, language=language, user_name=user_name)
            if reply:
                with self._dedup_lock:
                    self._last_prompt_norm = norm_prompt
                    self._last_prompt_time = time.monotonic()
                    self._last_reply = reply
            return reply
        finally:
            with self._dedup_lock:
                if self._inflight_prompt == norm_prompt:
                    self._inflight_prompt = ""

    def _route_think(self, user_input: str, language: str, user_name: str) -> str:
        now = time.monotonic()
        prev_mode = self.mode
        transition_notice = ""
        gemini_failure_reason = ""

        # 1. Try ONLINE AI (Gemini) if configured and not in quota cooldown
        if self._client is not None and genai_types is not None and now >= self._gemini_cooldown_until:
            system_instruction = self._build_system_instruction(language=language, user_name=user_name)
            contents = self._build_contents(user_input=user_input)
            ok, text_or_err, is_daily, code = self._call_gemini_with_backoff(contents, system_instruction)
            if ok:
                self.last_api_error = ""
                self.last_error_details = ""
                self.mode = MODE_ONLINE
                return text_or_err

            # Set circuit breaker so we don't keep retrying exhausted quotas
            gemini_failure_reason = text_or_err
            if code in (401, 403, 404):
                self._gemini_cooldown_until = float("inf")
            elif is_daily:
                self._gemini_cooldown_until = time.monotonic() + 3600.0
            else:
                self._gemini_cooldown_until = time.monotonic() + 60.0

        # 2. Try BACKUP AI (free Groq/OpenRouter/compatible endpoint) if configured & not cooled down
        if self.is_backup_configured() and time.monotonic() >= self._backup_cooldown_until:
            system_instruction = self._build_system_instruction(language=language, user_name=user_name)
            ok_b, reply_b = self._call_backup_ai(user_input=user_input, system_instruction=system_instruction)
            if ok_b:
                self.mode = MODE_BACKUP
                if prev_mode != MODE_BACKUP:
                    reason_prefix = gemini_failure_reason or "Primary Gemini AI is unavailable."
                    transition_notice = (
                        f"{reason_prefix} Switching to Backup AI ({self.backup_model}). "
                        if language not in ("hi", "hinglish")
                        else f"{reason_prefix} Main ab Backup AI par switch kar rahi hoon. "
                    )
                return f"{transition_notice}{reply_b}".strip()
            self._backup_cooldown_until = time.monotonic() + 300.0

        # 3. Switch to LOCAL MODE cleanly (no repeated "please wait" loops)
        self.mode = MODE_LOCAL
        local_reply = LocalKnowledgeEngine.respond(user_input, memory=self.memory, language=language)
        if prev_mode != MODE_LOCAL:
            if gemini_failure_reason:
                if language in ("hi", "hinglish"):
                    transition_notice = (
                        f"{gemini_failure_reason} Main ab Local Mode mein switch kar rahi hoon — "
                        "Windows commands, date/time, calculator, aur basic Python ya DSA help active hain.\n\n"
                    )
                else:
                    transition_notice = (
                        f"{gemini_failure_reason} Switching to Local Mode. "
                        "Windows automation, date/time, calculator, and limited Python or DSA reference remain active.\n\n"
                    )
            elif prev_mode != MODE_LOCAL:
                transition_notice = "Cloud AI is unavailable, switching to Local Mode.\n\n"
        return f"{transition_notice}{local_reply}".strip()

    def _call_gemini_with_backoff(self, contents: list, system_instruction: str) -> tuple[bool, str, bool, int | None]:
        """Try Gemini with bounded backoff on transient 429/503; immediately abort on daily 429."""
        last_exc: Exception | None = None

        for attempt in range(self.max_retries + 1):
            try:
                response = self._client.models.generate_content(
                    model=self.model,
                    contents=contents,
                    config=genai_types.GenerateContentConfig(
                        system_instruction=system_instruction,
                        temperature=0.6,
                        max_output_tokens=350,
                    ),
                )
                reply = (getattr(response, "text", None) or "").strip()
                return True, (reply or "I processed your request, but Gemini returned an empty response."), False, 200
            except Exception as exc:
                last_exc = exc
                code, status, msg = self._extract_error_info(exc)
                lowered = f"{status} {msg}".lower()
                is_daily = self._is_daily_quota(lowered)
                is_transient = (code in (429, 503) or "resource_exhausted" in lowered or "unavailable" in lowered) and not is_daily

                if is_transient and attempt < self.max_retries:
                    delay = self._extract_retry_delay(msg)
                    if delay is None:
                        delay = self.base_backoff_seconds * (2 ** attempt) + random.uniform(0.1, 0.4)
                    time.sleep(min(delay, 4.0))
                    continue
                break

        assert last_exc is not None
        code, status, msg = self._extract_error_info(last_exc)
        lowered = f"{status} {msg}".lower()
        self.last_error_details = f"HTTP {code} {status}: {msg}".strip()
        is_daily = self._is_daily_quota(lowered)

        if code == 429 or "resource_exhausted" in lowered or "quota" in lowered:
            if is_daily:
                self.last_api_error = f"Gemini daily quota exhausted (429 {status})"
                return False, "Gemini daily free-tier quota is exhausted (HTTP 429 RESOURCE_EXHAUSTED).", True, 429
            self.last_api_error = f"Gemini rate limit (429 {status})"
            return False, "Gemini rate limit reached (HTTP 429 RESOURCE_EXHAUSTED).", False, 429

        if code in (401, 403) or "api_key_invalid" in lowered or "permission_denied" in lowered:
            self.last_api_error = f"Invalid Gemini API key ({code})"
            return False, "Gemini API key is invalid or unauthorized.", False, code

        if code == 404 or "not_found" in lowered:
            self.last_api_error = f"Gemini model {self.model} not found (404)"
            return False, f"Gemini model `{self.model}` was not found (404).", False, 404

        self.last_api_error = f"Gemini unavailable ({code or 'network'})"
        return False, "Could not reach Gemini API.", False, code

    def _call_backup_ai(self, user_input: str, system_instruction: str) -> tuple[bool, str]:
        """Call optional free OpenAI-compatible Backup AI endpoint (Groq/OpenRouter)."""
        if not self.is_backup_configured():
            return False, ""

        messages = [{"role": "system", "content": system_instruction}]
        for item in self.memory.get_recent_messages(limit=self.max_history_messages):
            role = item.get("role", "user")
            text = (item.get("content") or "").strip()
            if role in ("user", "assistant") and text:
                messages.append({"role": role, "content": text[:320]})
        if len(messages) == 1 or messages[-1]["content"] != user_input.strip():
            messages.append({"role": "user", "content": user_input.strip()})

        headers = {
            "Authorization": f"Bearer {self.backup_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.backup_model,
            "messages": messages,
            "temperature": 0.6,
            "max_tokens": 350,
        }
        try:
            resp = requests.post(self.backup_base_url, headers=headers, json=payload, timeout=12)
            if resp.status_code != 200:
                self.last_api_error = f"Backup AI error (HTTP {resp.status_code})"
                return False, ""
            data = resp.json()
            text = (data["choices"][0]["message"]["content"] or "").strip()
            if text:
                self.last_api_error = ""
                return True, text
            return False, ""
        except Exception as exc:
            self.last_api_error = f"Backup AI unreachable ({exc})"
            return False, ""

    @staticmethod
    def _is_daily_quota(lowered: str) -> bool:
        if any(k in lowered for k in ("per day", "per_day", "perday", "daily", "limit: 0", "requestsperday")):
            return True
        if re.search(r"retry\s*(?:in|delay)?[:\s]+\d+\s*[mh]", lowered):
            return True
        return False

    @staticmethod
    def _extract_error_info(exc: Exception) -> tuple[int | None, str, str]:
        code = getattr(exc, "code", None)
        status = str(getattr(exc, "status", "") or "")
        msg = str(getattr(exc, "message", "") or exc)
        return code, status, msg

    @staticmethod
    def _extract_retry_delay(msg: str) -> float | None:
        match = re.search(r"retry\s*(?:in|delay)?[:\s]+(\d+(?:\.\d+)?)\s*s\b", msg, re.IGNORECASE)
        if match:
            try:
                return float(match.group(1))
            except ValueError:
                return None
        return None

    def _build_system_instruction(self, language: str, user_name: str) -> str:
        system_content = SYSTEM_PROMPT + f"\nCurrent primary user name: {user_name}."
        memory_context = self.memory.build_memory_context()
        if memory_context:
            system_content += f"\n\n--- Personal Memory Context ---\n{memory_context}"

        if language == "hi":
            system_content += "\n\nPreference for this turn: Reply in natural Hindi."
        elif language == "hinglish":
            system_content += "\n\nPreference for this turn: Reply in natural conversational Roman Hinglish matching the user."
        elif language == "en":
            system_content += "\n\nPreference for this turn: Reply in clear, friendly English."

        return system_content

    def _build_contents(self, user_input: str) -> list:
        contents = []
        history = self.memory.get_recent_messages(limit=self.max_history_messages)
        for item in history:
            role = item.get("role", "user")
            text = (item.get("content") or "").strip()
            if not text:
                continue
            if len(text) > 320:
                text = text[:320].rstrip() + "..."
            gemini_role = "model" if role == "assistant" else "user"
            contents.append(
                genai_types.Content(
                    role=gemini_role,
                    parts=[genai_types.Part.from_text(text=text)],
                )
            )

        clean_input = user_input.strip()
        if not history or (history[-1].get("content") or "").strip() != clean_input:
            contents.append(
                genai_types.Content(
                    role="user",
                    parts=[genai_types.Part.from_text(text=clean_input)],
                )
            )
        return contents
