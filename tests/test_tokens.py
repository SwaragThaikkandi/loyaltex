from loyaltex.latex.plain import to_plain
from loyaltex.latex.textsym import accent, ligatures
from loyaltex.latex.tokens import (
    BRACKET,
    CS,
    LB,
    MATH,
    PAR,
    RB,
    SPECIAL,
    TEXT,
    WS,
    Tok,
    TokenStream,
    detokenize,
    split_top_level,
    tokenize,
)
from loyaltex.xmlutil import attr, esc, t_elem


def kinds(src: str) -> list[tuple[str, str]]:
    return [(t.kind, t.text) for t in tokenize(src)]


def test_basic_tokens():
    assert kinds(r"\section{Hi} $x^2$ % gone") == [
        (CS, "section"),
        (LB, "{"),
        (TEXT, "Hi"),
        (RB, "}"),
        (WS, " "),
        (MATH, "$"),
        (TEXT, "x"),
        (SPECIAL, "^"),
        (TEXT, "2"),
        (MATH, "$"),
        (WS, " "),
    ]


def test_control_word_eats_space_and_paragraphs():
    assert kinds("\\LaTeX is\n\nnew") == [(CS, "LaTeX"), (TEXT, "is"), (PAR, "\n\n"), (TEXT, "new")]


def test_comment_keeps_blank_line_paragraph():
    assert (PAR, "\n\n") in kinds("a% comment\n\nb")
    assert kinds("a%\n   b") == [(TEXT, "a"), (TEXT, "b")]


def test_crlf_and_brackets_and_control_symbols():
    toks = kinds("a\r\n[b]\\%\\\\")
    assert (BRACKET, "[") in toks and (CS, "%") in toks and (CS, "\\") in toks


def test_tok_repr_eq_hash_source():
    t = Tok(CS, "alpha")
    assert t == Tok(CS, "alpha") and t != Tok(TEXT, "alpha") and t != "x"
    assert hash(t) == hash(Tok(CS, "alpha"))
    assert "alpha" in repr(t)
    assert Tok(PAR, "\n\n").source() == "\n\n"


def test_detokenize_roundtrip_spacing():
    assert detokenize(tokenize(r"\alpha x")) == r"\alpha x"
    assert detokenize(tokenize(r"\frac{a}{b}")) == r"\frac{a}{b}"


def test_stream_args():
    ts = TokenStream(tokenize(r"[opt [x] {y}] {arg} rest"))
    assert detokenize(ts.read_optarg() or []) == "opt [x] {y}"
    assert detokenize(ts.read_arg()) == "arg"
    assert ts.read_optarg() is None
    assert ts.read_arg()[0].text == "r"  # single char of a text token
    assert ts.next() == Tok(TEXT, "est")
    assert ts.at_end() and ts.next() is None and ts.peek() is None
    assert ts.read_arg() == []


def test_stream_star_push_and_env_body():
    ts = TokenStream(tokenize(r"*x \begin{a}\begin{a}y\end{a}\end{a} tail"))
    assert ts.read_star()
    assert ts.next() == Tok(TEXT, "x")
    ts.push([Tok(TEXT, "p1"), Tok(TEXT, "p2")])
    assert ts.next().text == "p1" and ts.peek().text == "p2"
    ts.next()
    ts.skip_ws()
    assert ts.next() == Tok(CS, "begin")
    ts.read_arg()
    body = ts.read_env_body("a")
    assert detokenize(body) == r"\begin{a}y\end{a}"
    ts2 = TokenStream(tokenize("*more"))
    assert ts2.read_star() and ts2.next().text == "more"
    assert TokenStream(tokenize(r"\begin{x}")).read_env_body("y")  # unterminated
    assert TokenStream(tokenize("{unclosed")).read_arg()


def test_skip_ws_par_and_text_arg():
    ts = TokenStream(tokenize(" \n\n {a b}"))
    ts.skip_ws_par()
    assert ts.read_text_arg() == "a b"


def test_split_top_level():
    parts = split_top_level(tokenize(r"a & {b & c} & \begin{x} d & e \end{x}"), SPECIAL, "&")
    assert len(parts) == 3


def test_text_helpers():
    assert ligatures("``quote'' -- and --- it's") == "“quote” – and — it’s"
    assert ligatures("plain") == "plain"
    assert accent("'", "e") == "é" and accent('"', "o") == "ö" and accent("c", "c") == "ç"
    assert accent("'", "ı") == "í" and accent("'", "") == "´" and accent("zz", "a") == "a"
    assert esc("a<b & c>") == "a&lt;b &amp; c&gt;" and esc("x\x01y") == "xy"
    assert attr('"q"\n\x02') == "&quot;q&quot;&#10;"
    assert (
        t_elem(" pad") == '<w:t xml:space="preserve"> pad</w:t>' and t_elem("x") == "<w:t>x</w:t>"
    )


def test_to_plain():
    assert to_plain("") == ""
    assert to_plain("simple -- text") == "simple – text"
    assert to_plain(r"Gr{\"o}bner \& {\'E}cole~\emph{fine}") == "Gröbner & École fine"
    assert to_plain(r"$\alpha$-helix with $\sum$ and $\sin x^2_1$") == "α-helix with ∑ and sin x21"
    assert to_plain(r"see \cite{x} \href{https://a}{link} \url{u} \\ end \foo") == "see link u end"
    assert to_plain(r"\textbf{A} [b] a#b") == "A [b] a#b"
