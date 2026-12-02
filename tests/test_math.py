import pytest

from loyaltex.math import MathConverter, latex_to_omml
from loyaltex.math.omml import _func_arg_end, _nary_end
from loyaltex.math.symbols import map_alphabet

from .conftest import omml_root


def om(latex: str) -> str:
    xml = latex_to_omml(latex)
    omml_root(xml)  # must be well-formed
    return xml


@pytest.mark.parametrize(
    ("latex", "expected"),
    [
        (r"\frac{a}{b}", "<m:f><m:num>"),
        (r"\dfrac12", "<m:den><m:r><m:t>2</m:t>"),
        (r"\tfrac{1}{2}", "<m:f>"),
        (r"\cfrac[l]{1}{2}", "<m:f>"),
        (r"\binom{n}{k}", '<m:type m:val="noBar"/>'),
        (r"\genfrac{(}{)}{0pt}{}{n}{k}", '<m:begChr m:val="("/>'),
        (r"\genfrac{}{}{1pt}{}{a}{b}", "<m:f><m:num>"),
        (r"\sqrt{x}", '<m:degHide m:val="1"/>'),
        (r"\sqrt[3]{x}", "<m:deg><m:r><m:t>3</m:t>"),
        (r"x_i^2", "<m:sSubSup>"),
        (r"x^2_i", "<m:sSubSup>"),
        (r"{}^{14}C", "<m:sSup><m:e></m:e>"),
        (r"f'(x) + g''", "″"),
        (r"x'^2", "′2"),
        (r"\sum_{i=1}^{n} a_i", '<m:chr m:val="∑"/>'),
        (r"\int\limits_0^1 f", '<m:limLoc m:val="undOvr"/>'),
        (r"\sum\nolimits_i x", '<m:limLoc m:val="subSup"/>'),
        (r"\oint x", '<m:subHide m:val="1"/><m:supHide m:val="1"/>'),
        (r"\lim_{n\to\infty} a_n", "<m:limLow>"),
        (r"\max^{k} x", "<m:limUpp>"),
        (r"\sin^2 x", "<m:func><m:fName><m:sSup>"),
        (r"\log_2 n", "<m:fName><m:sSub>"),
        (r"\sin", '<m:sty m:val="p"/></m:rPr><m:t>sin</m:t>'),
        (r"\cos(x+y)", "<m:e><m:r><m:t>(x+y)</m:t>"),
        (r"\left( x \middle| y \right]", '<m:sepChr m:val="|"/>'),
        (r"\left. x \right\rangle", '<m:begChr m:val=""/>'),
        (r"\left\{ x \right.", '<m:begChr m:val="{"/>'),
        (r"\left< a \right>", "⟨"),
        (r"\bigl( x \bigr)", "<m:t>(x)</m:t>"),
        (r"\hat{x} \vec v \bar{y} \dot a", '<m:chr m:val="⃗"/>'),
        (r"\overline{AB}", '<m:pos m:val="top"/>'),
        (r"\underline{AB}", '<m:pos m:val="bot"/>'),
        (r"\overbrace{a+b}^{n}", "<m:limUpp><m:e><m:groupChr>"),
        (r"\underbrace{a+b}_{n}", "<m:limLow><m:e><m:groupChr>"),
        (r"\overrightarrow{AB}", '<m:chr m:val="→"/>'),
        (r"\overset{!}{=}", "<m:limUpp>"),
        (r"\underset{x}{\arg\min}", "<m:limLow>"),
        (r"\stackrel{def}{=}", "<m:limUpp>"),
        (r"\xrightarrow[below]{above}", "<m:limLow>"),
        (r"\begin{pmatrix} 1 & 2 \\ 3 & 4 \end{pmatrix}", '<m:count m:val="2"/>'),
        (r"\begin{bmatrix} a \\ b \\ \end{bmatrix}", '<m:begChr m:val="["/>'),
        (r"\begin{vmatrix} a \end{vmatrix}", '<m:begChr m:val="|"/>'),
        (r"\begin{matrix} a & b \end{matrix}", "<m:m>"),
        (r"\begin{pmatrix*}[r] -1 & 2 \end{pmatrix*}", '<m:mcJc m:val="right"/>'),
        (r"\begin{smallmatrix} a \end{smallmatrix}", "<m:m>"),
        (r"\begin{cases} 1 & x>0 \\ 0 & \text{else} \end{cases}", '<m:endChr m:val=""/>'),
        (r"\begin{rcases} a \end{rcases}", '<m:endChr m:val="}"/>'),
        (r"\begin{array}{l|cr} a & b & c \end{array}", '<m:mcJc m:val="left"/>'),
        (r"\begin{aligned} a &= b \\ c &= d \end{aligned}", '<m:mcJc m:val="right"/>'),
        (r"\begin{alignedat}{2} a &= b \end{alignedat}", "<m:m>"),
        (r"\begin{gathered} a \\ b \end{gathered}", '<m:mcJc m:val="center"/>'),
        (r"\begin{unknownenv} a \end{unknownenv}", "<m:m>"),
        (r"\begin{CD} A @>>> B \end{CD}", "<m:oMath></m:oMath>"),
        (r"\mathbb{R} \mathcal{L} \mathfrak{g} \mathsf{A} \mathtt{1}", "ℝ"),
        (r"\mathbf{x} \boldsymbol\alpha", '<m:sty m:val="b"/>'),
        (r"\mathrm{d}x", '<m:sty m:val="p"/>'),
        (r"{\rm e}^{x} {\bf v}", '<m:sty m:val="b"/>'),
        (r"\text{if } x \textbf{bold} \textit{it}", "<m:nor/>"),
        (r"\text{where $x>0$}", "<m:t>x&gt;0</m:t>"),
        (r"\operatorname{tr} A", "<m:func>"),
        (r"\operatorname*{arg\,max}_x f", "<m:limLow>"),
        (r"\mathop{\mathrm{ess\,sup}}\limits_x f", "<m:limLow>"),
        (r"\not\in \not= \not\subset \not\equiv \not\leq \not\triangleleft \not a", "∉"),
        (r"\boxed{E=mc^2}", "<m:borderBox>"),
        (r"\cancel{x} \bcancel{y} \xcancel{z}", "strikeBLTR"),
        (r"\phantom{x}\hphantom{y}\vphantom{z}", "<m:phant>"),
        (r"a \pmod{n} \bmod b \pod{m}", "mod"),
        (r"\abs{x} \norm{v} \ket{\psi} \bra{\phi} \braket{a} \ceil{x} \floor{y}", "‖"),
        (r"\set{1,2}", '<m:begChr m:val="{"/>'),
        (r"\sum_{\substack{i<j \\ j<k}} x", "<m:eqArr>"),
        (r"\substack x", "<m:eqArr>"),
        (r"a\,b\;c\:d\!e\quad f\qquad g \ h~i", " "),
        (r"\hspace{1cm} \hspace*{2pt}", " "),
        (r"\color{red} x \textcolor{blue}{y} \colorbox{c}{z}", "<m:t>xyz</m:t>"),
        (r"x \label{eq} \tag*{A} \nonumber", "<m:t>x</m:t>"),
        (r"\{ \} \| \_ \% \# \$ \&", "‖"),
        (r"\dots \cdots \ddots \vdots", "⋯"),
        (r"\iff \implies \mapsto", "⟺"),
        (r"\undefinedmacro x", "<m:t>undefinedmacro</m:t>"),
        (r"a & b \\ c", "<m:t>abc</m:t>"),
        (r"x = }{ y", "<m:t>x=y</m:t>"),
        (r"\displaystyle\sum x \limits", "∑"),
        (r"\big| x \Big\| \bigg\langle", "⟨"),
        (r"- a * b < c", "−"),
    ],
)
def test_constructs(latex: str, expected: str) -> None:
    assert expected in om(latex)


def test_nary_body_extent():
    xml = om(r"\sum_i a_i b_i + c")
    body = xml.split("<m:e>", 1)[1]
    assert "+" not in body.split("</m:nary>")[0]
    assert "+" in xml.split("</m:nary>")[1]
    nested = om(r"\sum_i \sum_j a_{ij} = 0")
    assert nested.count("<m:nary>") == 2 and "=" in nested.rsplit("</m:nary>", 1)[1]
    paren = om(r"\sum_i (a_i + b_i) - 1")
    body = paren.split("<m:e>", 1)[1].rsplit("</m:nary>", 1)[0]
    assert "<m:t>(</m:t>" in body and "+" in body
    assert "<m:t>−1</m:t>" in paren.rsplit("</m:nary>", 1)[1]
    unary = om(r"\int -f")
    assert "<m:e><m:r><m:t>−f</m:t>" in unary


def test_fold_helpers_edges():
    conv = MathConverter()
    items = conv.parse(r"( a")  # unbalanced paren for func arg
    assert _func_arg_end(items, 0) == len(items)
    items2 = conv.parse(r"a ) b")
    assert _nary_end(items2, 0) == 1
    func_no_arg = om(r"\sin = 0")
    assert "<m:func>" not in func_no_arg and "sin" in func_no_arg


def test_converter_cache_font_warn_and_recursion():
    warnings: list[str] = []
    conv = MathConverter(font="Latin Modern Math", warn=warnings.append)
    a = conv.omml(r"\foo x")
    assert conv.omml(r"\foo x") == a
    assert 'w:ascii="Latin Modern Math"' in a
    conv.omml(r"\foo y")
    assert warnings == ["unsupported math command \\foo"]
    deep = "{" * 3000 + "x" + "}" * 3000
    assert "<m:nor/>" in conv.omml(deep)
    assert any("too deeply" in w for w in warnings)


def test_display_and_grid():
    conv = MathConverter()
    assert conv.omml_para("x", "left").startswith(
        '<m:oMathPara><m:oMathParaPr><m:jc m:val="left"/>'
    )
    lead = conv.omml_para("= b", "left", lead_rel=True)
    assert " " in lead
    grid = conv.grid_omml([["a", "= b"], ["c", "= d"]], ["right", "left"])
    omml_root(grid)
    assert grid.count("<m:mr>") == 2 and " " in grid
    assert "∑" in latex_to_omml(r"\sum x", display=True)


def test_custom_text_fn():
    conv = MathConverter(text_fn=lambda s: s.upper())
    assert "<m:t>HI</m:t>" in conv.omml(r"\text{hi}")
    assert '<m:t xml:space="preserve"> A </m:t>' in conv.omml(r"\text{ a }")


def test_alphabets():
    assert map_alphabet("bb", "RZa1") == "ℝℤ𝕒𝟙"
    assert map_alphabet("cal", "BLx") == "ℬℒ𝓍"
    assert map_alphabet("frak", "gH") == "𝔤ℌ"
    assert map_alphabet("nope", "x") == "x"
    assert map_alphabet("cal", "1") == "1"
