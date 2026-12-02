"""Symbol tables for the math engine.

Every entry maps a LaTeX control word to a Unicode character plus its TeX
math class, which drives spacing decisions and how far n-ary operators
(``\\sum``, ``\\int``...) extend to the right.
"""

from __future__ import annotations

ORD = "ord"
BIN = "bin"
REL = "rel"
OPEN = "open"
CLOSE = "close"
PUNCT = "punct"


def _table(cls: str, spec: str) -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    for line in spec.split():
        name, _, char = line.partition("=")
        out[name] = (char, cls)
    return out


SYMBOLS: dict[str, tuple[str, str]] = {}

# Greek ------------------------------------------------------------------
SYMBOLS.update(
    _table(
        ORD,
        """
alpha=α beta=β gamma=γ delta=δ epsilon=ϵ varepsilon=ε zeta=ζ eta=η theta=θ
vartheta=ϑ iota=ι kappa=κ varkappa=ϰ lambda=λ mu=μ nu=ν xi=ξ omicron=ο pi=π
varpi=ϖ rho=ρ varrho=ϱ sigma=σ varsigma=ς tau=τ upsilon=υ phi=ϕ varphi=φ chi=χ
psi=ψ omega=ω digamma=ϝ Gamma=Γ Delta=Δ Theta=Θ Lambda=Λ Xi=Ξ Pi=Π Sigma=Σ
Upsilon=Υ Phi=Φ Psi=Ψ Omega=Ω varGamma=𝛤 varDelta=𝛥 varTheta=𝛩 varLambda=𝛬
varXi=𝛯 varPi=𝛱 varSigma=𝛴 varUpsilon=𝛶 varPhi=𝛷 varPsi=𝛹 varOmega=𝛺
""",
    )
)

# Ordinary symbols ---------------------------------------------------------
SYMBOLS.update(
    _table(
        ORD,
        """
infty=∞ partial=∂ nabla=∇ forall=∀ exists=∃ nexists=∄ emptyset=∅ varnothing=∅
neg=¬ lnot=¬ aleph=ℵ beth=ℶ gimel=ℷ hbar=ℏ hslash=ℏ ell=ℓ wp=℘ Re=ℜ Im=ℑ
angle=∠ measuredangle=∡ sphericalangle=∢ triangle=△ square=□ Box=□
blacksquare=■ blacktriangle=▲ top=⊤ bot=⊥ prime=′ backprime=‵ backslash=∖
ldots=… cdots=⋯ vdots=⋮ ddots=⋱ adots=⋰ dots=… dotsc=… dotsb=⋯ dotsm=⋯ dotsi=⋯
dotso=… hdots=… therefore=∴ because=∵ surd=√ flat=♭ natural=♮ sharp=♯
clubsuit=♣ diamondsuit=♢ heartsuit=♡ spadesuit=♠ checkmark=✓ dag=† ddag=‡
S=§ P=¶ copyright=© degree=° imath=ı jmath=ȷ mho=℧ eth=ð complement=∁ Finv=Ⅎ
Game=⅁ diagup=╱ diagdown=╲ lozenge=◊ blacklozenge=⧫ bigstar=★ circledS=Ⓢ
Bbbk=𝕜 varkappa=ϰ pounds=£ yen=¥ euro=€ maltese=✠ infin=∞ AA=Å
""",
    )
)

# Binary operators ---------------------------------------------------------
SYMBOLS.update(
    _table(
        BIN,
        """
pm=± mp=∓ times=× div=÷ cdot=⋅ ast=∗ star=⋆ circ=∘ bullet=∙ oplus=⊕ ominus=⊖
otimes=⊗ oslash=⊘ odot=⊙ cap=∩ cup=∪ sqcap=⊓ sqcup=⊔ vee=∨ lor=∨ wedge=∧ land=∧
setminus=∖ smallsetminus=∖ wr=≀ diamond=⋄ bigtriangleup=△ bigtriangledown=▽
triangleleft=◃ triangleright=▹ uplus=⊎ amalg=⨿ dagger=† ddagger=‡ cdotp=·
ltimes=⋉ rtimes=⋊ bowtie=⋈ dotplus=∔ divideontimes=⋇ boxplus=⊞ boxminus=⊟
boxtimes=⊠ boxdot=⊡ circledast=⊛ circledcirc=⊚ circleddash=⊝ intercal=⊺
barwedge=⊼ veebar=⊻ curlywedge=⋏ curlyvee=⋎ centerdot=⋅ Cap=⋒ Cup=⋓
""",
    )
)

# Relations ----------------------------------------------------------------
SYMBOLS.update(
    _table(
        REL,
        """
leq=≤ le=≤ geq=≥ ge=≥ neq=≠ ne=≠ equiv=≡ approx=≈ sim=∼ simeq=≃ cong=≅ propto=∝
ll=≪ gg=≫ lll=⋘ ggg=⋙ subset=⊂ supset=⊃ subseteq=⊆ supseteq=⊇ subsetneq=⊊
supsetneq=⊋ nsubseteq=⊈ nsupseteq=⊉ in=∈ ni=∋ owns=∋ notin=∉ perp=⊥ parallel=∥
nparallel=∦ mid=∣ nmid=∤ vdash=⊢ dashv=⊣ models=⊨ vDash=⊨ Vdash=⊩ nvdash=⊬
prec=≺ succ=≻ preceq=⪯ succeq=⪰ asymp=≍ doteq=≐ leqslant=⩽ geqslant=⩾ lesssim=≲
gtrsim=≳ lessapprox=⪅ gtrapprox=⪆ triangleq=≜ coloneqq=≔ eqqcolon=≕ coloneq=≔
approxeq=≊ nleq=≰ ngeq=≱ nless=≮ ngtr=≯ nsim=≁ ncong=≇ sqsubset=⊏ sqsupset=⊐
sqsubseteq=⊑ sqsupseteq=⊒ lhd=⊲ rhd=⊳ unlhd=⊴ unrhd=⊵ smile=⌣ frown=⌢ bumpeq=≏
Bumpeq=≎ eqcirc=≖ circeq=≗ risingdotseq=≓ fallingdotseq=≒ backsim=∽ thicksim=∼
thickapprox=≈ varpropto=∝ between=≬ pitchfork=⋔ lessgtr=≶ gtrless=≷ ltimes=⋉
to=→ rightarrow=→ leftarrow=← gets=← leftrightarrow=↔ Rightarrow=⇒ Leftarrow=⇐
Leftrightarrow=⇔ iff=⟺ implies=⟹ impliedby=⟸ mapsto=↦ longmapsto=⟼
longrightarrow=⟶ longleftarrow=⟵ longleftrightarrow=⟷ Longrightarrow=⟹
Longleftarrow=⟸ Longleftrightarrow=⟺ uparrow=↑ downarrow=↓ updownarrow=↕
Uparrow=⇑ Downarrow=⇓ Updownarrow=⇕ nearrow=↗ searrow=↘ swarrow=↙ nwarrow=↖
hookrightarrow=↪ hookleftarrow=↩ rightharpoonup=⇀ rightharpoondown=⇁
leftharpoonup=↼ leftharpoondown=↽ rightleftharpoons=⇌ leftrightharpoons=⇋
leadsto=⇝ rightrightarrows=⇉ leftleftarrows=⇇ twoheadrightarrow=↠
twoheadleftarrow=↞ rightsquigarrow=⇝ leftrightsquigarrow=↭ curvearrowright=↷
curvearrowleft=↶ circlearrowright=↻ circlearrowleft=↺ Lsh=↰ Rsh=↱ multimap=⊸
nrightarrow=↛ nleftarrow=↚ nRightarrow=⇏ nLeftarrow=⇍ nleftrightarrow=↮
nLeftrightarrow=⇎ longleftrightarrows=⟷ mapsfrom=↤ dashrightarrow=⇢
dashleftarrow=⇠ upuparrows=⇈ downdownarrows=⇊ restriction=↾ propto=∝ Join=⋈
""",
    )
)

# Punctuation --------------------------------------------------------------
SYMBOLS.update(_table(PUNCT, "colon=: ldotp=. cdotp=·"))

# Delimiters (usable bare or after \left / \right / \big...) ----------------
DELIMS: dict[str, str] = {
    "langle": "⟨",
    "rangle": "⟩",
    "lceil": "⌈",
    "rceil": "⌉",
    "lfloor": "⌊",
    "rfloor": "⌋",
    "lvert": "|",
    "rvert": "|",
    "lVert": "‖",
    "rVert": "‖",
    "vert": "|",
    "Vert": "‖",
    "|": "‖",
    "{": "{",
    "}": "}",
    "lbrace": "{",
    "rbrace": "}",
    "lbrack": "[",
    "rbrack": "]",
    "llbracket": "⟦",
    "rrbracket": "⟧",
    "ulcorner": "⌜",
    "urcorner": "⌝",
    "llcorner": "⌞",
    "lrcorner": "⌟",
    "lgroup": "⟮",
    "rgroup": "⟯",
    "lmoustache": "⎰",
    "rmoustache": "⎱",
    "uparrow": "↑",
    "downarrow": "↓",
    "updownarrow": "↕",
    "Uparrow": "⇑",
    "Downarrow": "⇓",
    "Updownarrow": "⇕",
    "backslash": "∖",
    "slash": "/",
}
OPEN_DELIMS = {"⟨", "⌈", "⌊", "{", "[", "(", "⟦", "⌜", "⌞", "⟮", "⎰"}
CLOSE_DELIMS = {"⟩", "⌉", "⌋", "}", "]", ")", "⟧", "⌝", "⌟", "⟯", "⎱"}

for _name, _ch in DELIMS.items():
    if _name not in SYMBOLS:
        if _ch in OPEN_DELIMS:
            SYMBOLS[_name] = (_ch, OPEN)
        elif _ch in CLOSE_DELIMS:
            SYMBOLS[_name] = (_ch, CLOSE)
        else:
            SYMBOLS[_name] = (_ch, ORD)

# n-ary operators: name -> (char, limits_under_over_by_default)
NARY: dict[str, tuple[str, bool]] = {
    "sum": ("∑", True),
    "prod": ("∏", True),
    "coprod": ("∐", True),
    "bigcup": ("⋃", True),
    "bigcap": ("⋂", True),
    "bigoplus": ("⨁", True),
    "bigotimes": ("⨂", True),
    "bigodot": ("⨀", True),
    "biguplus": ("⨄", True),
    "bigsqcup": ("⨆", True),
    "bigvee": ("⋁", True),
    "bigwedge": ("⋀", True),
    "int": ("∫", False),
    "iint": ("∬", False),
    "iiint": ("∭", False),
    "iiiint": ("⨌", False),
    "oint": ("∮", False),
    "oiint": ("∯", False),
    "oiiint": ("∰", False),
    "intop": ("∫", False),
    "smallint": ("∫", False),
    "varointclockwise": ("∲", False),
    "ointctrclockwise": ("∳", False),
}

# Function names typeset upright; the second set takes limits underneath.
FUNCTIONS = frozenset(
    "sin cos tan cot sec csc arcsin arccos arctan arccot sinh cosh tanh coth sech "
    "csch log ln lg exp arg deg dim hom ker sgn tr Tr rank diag erf erfc Var Cov "
    "cov var".split()
)
FUNCTIONS_LIMITS = frozenset(
    "lim liminf limsup max min sup inf det gcd lcm Pr injlim projlim argmax argmin "
    "esssup essinf".split()
)
_FUNC_DISPLAY = {
    "liminf": "lim inf",
    "limsup": "lim sup",
    "injlim": "inj lim",
    "projlim": "proj lim",
    "argmax": "arg max",
    "argmin": "arg min",
    "esssup": "ess sup",
    "essinf": "ess inf",
}


def function_text(name: str) -> str:
    return _FUNC_DISPLAY.get(name, name)


# Accents: name -> (combining char, is_wide)
ACCENTS: dict[str, str] = {
    "hat": "̂",
    "widehat": "̂",
    "check": "̌",
    "widecheck": "̌",
    "tilde": "̃",
    "widetilde": "̃",
    "acute": "́",
    "grave": "̀",
    "dot": "̇",
    "ddot": "̈",
    "dddot": "⃛",
    "ddddot": "⃜",
    "breve": "̆",
    "bar": "̅",
    "vec": "⃗",
    "mathring": "̊",
}

# \not<rel> shortcuts
NEGATIONS: dict[str, str] = {
    "=": "≠",
    "<": "≮",
    ">": "≯",
    "in": "∉",
    "subset": "⊄",
    "supset": "⊅",
    "subseteq": "⊈",
    "supseteq": "⊉",
    "equiv": "≢",
    "sim": "≁",
    "approx": "≉",
    "cong": "≇",
    "leq": "≰",
    "geq": "≱",
    "le": "≰",
    "ge": "≱",
    "mid": "∤",
    "parallel": "∦",
    "exists": "∄",
    "ni": "∌",
    "simeq": "≄",
    "prec": "⊀",
    "succ": "⊁",
}

# Spacing commands -> Unicode spaces that Word's math engine honours.
SPACES: dict[str, str] = {
    ",": " ",
    "thinspace": " ",
    ":": " ",
    ">": " ",
    "medspace": " ",
    ";": " ",
    "thickspace": " ",
    "!": "",
    "negthinspace": "",
    "negmedspace": "",
    "negthickspace": "",
    " ": " ",
    "quad": " ",
    "qquad": "  ",
    "enspace": " ",
    "space": " ",
    "nobreakspace": " ",
}

# Single characters -> (output char, class)
CHAR_CLASS: dict[str, tuple[str, str]] = {
    "+": ("+", BIN),
    "-": ("−", BIN),
    "*": ("∗", BIN),
    "=": ("=", REL),
    "<": ("<", REL),
    ">": (">", REL),
    ":": (":", REL),
    ",": (",", PUNCT),
    ";": (";", PUNCT),
    "(": ("(", OPEN),
    "[": ("[", OPEN),
    ")": (")", CLOSE),
    "]": ("]", CLOSE),
    "!": ("!", CLOSE),
    "?": ("?", CLOSE),
    "|": ("|", ORD),
    "/": ("/", ORD),
    ".": (".", ORD),
    "@": ("@", ORD),
    "`": ("‘", ORD),
    '"': ("″", ORD),
}

# --------------------------------------------------------------------------
# Mathematical alphanumeric alphabets
# --------------------------------------------------------------------------
_EXCEPTIONS: dict[str, dict[str, str]] = {
    "bb": {"C": "ℂ", "H": "ℍ", "N": "ℕ", "P": "ℙ", "Q": "ℚ", "R": "ℝ", "Z": "ℤ"},
    "cal": {
        "B": "ℬ",
        "E": "ℰ",
        "F": "ℱ",
        "H": "ℋ",
        "I": "ℐ",
        "L": "ℒ",
        "M": "ℳ",
        "R": "ℛ",
        "e": "ℯ",
        "g": "ℊ",
        "o": "ℴ",
    },
    "frak": {"C": "ℭ", "H": "ℌ", "I": "ℑ", "R": "ℜ", "Z": "ℨ"},
}
_STARTS: dict[str, tuple[int, int, int | None]] = {
    # alphabet: (A, a, 0)
    "bb": (0x1D538, 0x1D552, 0x1D7D8),
    "cal": (0x1D49C, 0x1D4B6, None),
    "frak": (0x1D504, 0x1D51E, None),
    "sf": (0x1D5A0, 0x1D5BA, 0x1D7E2),
    "tt": (0x1D670, 0x1D68A, 0x1D7F6),
}


def map_alphabet(alphabet: str, text: str) -> str:
    """Map ASCII letters/digits of *text* into a Unicode math alphabet."""
    starts = _STARTS.get(alphabet)
    if starts is None:
        return text
    exc = _EXCEPTIONS.get(alphabet, {})
    up, low, dig = starts
    out = []
    for ch in text:
        if ch in exc:
            out.append(exc[ch])
        elif "A" <= ch <= "Z":
            out.append(chr(up + ord(ch) - 65))
        elif "a" <= ch <= "z":
            out.append(chr(low + ord(ch) - 97))
        elif "0" <= ch <= "9" and dig is not None:
            out.append(chr(dig + ord(ch) - 48))
        else:
            out.append(ch)
    return "".join(out)
