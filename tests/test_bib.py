from loyaltex.bib import CitationEngine, parse_bibtex, parse_names
from loyaltex.bib.style import (
    alpha_label,
    detect_style,
    format_apa,
    format_ieee,
    short_authors,
)
from loyaltex.bib.word_sources import item_props, source_xml, sources_part
from loyaltex.latex.reader import LatexReader
from loyaltex.model import BibItem, Cite, Document, Link, Meta, Text

from .conftest import omml_root

BIB = r"""
% a comment line
@comment{ignored {nested} }
@preamble{ "\newcommand{\noop}[1]{}" }
@string{ jnl = "Journal of " # {Tests} }
@string(bad)
@article{smith2020,
  author = {Smith, John and Doe, Jane A.},
  title = {A {GPU} study of \emph{things}},
  journal = jnl, year = 2020, volume = {3}, number = "2", pages = {10-20},
  doi = {https://doi.org/10.1/abc}, month = mar,
}
@book{knuth, author = "Donald E. Knuth", title = "The {\TeX}book", publisher = {AW},
  address = {Reading}, edition = {3rd}, year = {1986}}
@inproceedings{conf, author = {van der Berg, Hans and Li, X. and Others},
  title = {Conf paper}, booktitle = {Proc. Conf}, pages = {1--2}, year = {2019},
  editor = {Ed, One and Ed, Two}, publisher = {ACM}}
@incollection{coll, author = {A, B}, editor = {E, F}, title = {Chapter},
  booktitle = {Book}, year = {2001}, pages = {5}}
@phdthesis{thesis, author = {Student, S.}, title = {Thesis}, school = {MIT}, year = {2010}}
@mastersthesis{ms, author = {M, S}, title = {MS}, school = {U}, year = {2011}}
@techreport{tr, author = {{World Health Organization}}, title = {Report},
  institution = {WHO}, number = {7}, year = {2015}}
@misc{web, title = {Website}, howpublished = {Online}, url = {https://ex.org}, year = {2021},
  note = {Accessed}}
@online{nodate, author = {Jr, Last, First}, title = {No date}}
@article{smith2020b, author = {Smith, John and Doe, Jane A.}, title = {Second},
  journal = {J}, year = {2020}}
@article{many, author = {A, A and B, B and C, C and D, D and E, E and F, F and G, G},
  title = {Many}, journal = {J}, year = {1999}, date = {1999-01-01}}
@article{smith2020, title = {duplicate key ignored}}
@article(paren, author = {P, Q}, title = {Paren}, year = 2000)
"""


def entries():
    return parse_bibtex(BIB)


def doc_with(cites, **kw) -> Document:
    return Document([], Meta(), {}, [], kw.pop("bib_style", None), list(cites), **kw)


def test_parse_bibtex_fields_strings_and_names():
    e = entries()
    s = e["smith2020"]
    assert s.type == "article" and s.get("journal") == "Journal of Tests"
    assert s.get("title") == "A GPU study of things" and s.get("month") == "March"
    assert s.get("number") == "2" and s.year == "2020"
    assert e["paren"].get("title") == "Paren"
    assert e["many"].year == "1999" and e["nodate"].year == ""
    assert e["smith2020"].get("missing") == ""
    names = e["conf"].persons()
    assert names[0].von == "van der" and names[0].last == "Berg" and names[-1].others
    assert e["tr"].persons()[0].corporate
    assert e["nodate"].persons()[0].jr == "Last"
    assert len(entries()) == 12


def test_parse_names_variants():
    ps = parse_names(r"Jean-Paul Sartre and Ludwig van Beethoven and {Ministry of X} and Plato")
    assert ps[0].initials() == "J.-P." and ps[1].von == "van" and ps[1].last == "Beethoven"
    assert ps[2].corporate and ps[3].last == "Plato"
    assert parse_names("de la Fontaine, Jean")[0].von == "de la"
    assert parse_names("") == []
    assert parse_names("{Not} {Corp} Name")[0].last == "Name"


def test_detect_style():
    assert detect_style(doc_with([]), "apa") == ("authoryear", True)
    assert detect_style(doc_with([]), "alpha") == ("alpha", True)
    assert detect_style(doc_with([]), "numeric") == ("numeric", False)
    assert detect_style(doc_with([], biblatex_style="apa")) == ("authoryear", True)
    assert detect_style(doc_with([], biblatex_style="alphabetic")) == ("alpha", True)
    assert detect_style(doc_with([], biblatex_style="ieee")) == ("numeric", True)
    assert detect_style(doc_with([], bib_style="alpha")) == ("alpha", True)
    assert detect_style(doc_with([], bib_style="plainnat")) == ("authoryear", True)
    assert detect_style(doc_with([], bib_style="plainnat", natbib_numbers=True)) == (
        "numeric",
        True,
    )
    assert detect_style(doc_with([], bib_style="plain")) == ("numeric", True)
    assert detect_style(doc_with([], bib_style="IEEEtran")) == ("numeric", False)


def test_numeric_engine_and_citations():
    warns: list[str] = []
    doc = doc_with(["knuth", "smith2020", "missing"])
    eng = CitationEngine(doc, entries=entries(), warn=warns.append)
    assert eng.order == ["knuth", "smith2020"] and eng.numeric
    segs = eng.cite(Cite(["smith2020", "knuth", "missing"], "p", "see", "p. 2"))
    assert "".join(s.text for s in segs) == "[see 1, 2, ?, p. 2]"
    assert [s.key for s in segs if s.key] == ["knuth", "smith2020"]
    t = eng.cite(Cite(["smith2020", "knuth"], "t", post="ch. 1"))
    assert "".join(s.text for s in t) == "Smith and Doe [2] and Knuth [1, ch. 1]"
    assert "".join(s.text for s in eng.cite(Cite(["knuth"], "author"))) == "Knuth"
    assert "".join(s.text for s in eng.cite(Cite(["knuth"], "year"))) == "1986"
    assert "".join(s.text for s in eng.cite(Cite(["knuth"], "num"))) == "1"
    assert "".join(s.text for s in eng.cite(Cite(["knuth"], "p_noparen"))) == "1"
    assert "".join(s.text for s in eng.cite(Cite(["missing"], "t"))) == "?"
    assert "".join(s.text for s in eng.cite(Cite(["missing"], "p"))) == "[?]"
    full = eng.cite(Cite(["knuth", "nope"], "full"))
    assert full[0].text.startswith("D. E. Knuth") and full[-1].text == "[nope?]"
    title = eng.cite(Cite(["knuth", "nope"], "title"))
    assert title[0].text == "The TeXbook" and title[-1].text == "nope"
    assert any("not found" in w for w in warns) and any("undefined" in w for w in warns)


def test_alpha_engine_and_labels():
    e = entries()
    doc = doc_with(["smith2020", "smith2020b", "conf", "many", "tr", "web"], bib_style="alpha")
    eng = CitationEngine(doc, entries=e)
    labels = {r.key: r.cite_label for r in eng.records()}
    assert labels["smith2020"].startswith("SD20") and labels["smith2020b"] in ("SD20a", "SD20b")
    assert labels["many"] == "ABCD+99" and labels["tr"] == "Wor15" and labels["web"] == "Web21"
    assert alpha_label(e["conf"]) == "BL19"


def test_authoryear_engine_disambiguation_and_modes():
    doc = doc_with(["smith2020", "smith2020b", "conf", "knuth"], bib_style="apalike")
    eng = CitationEngine(doc, entries=entries())
    years = {r.key: r.year for r in eng.records()}
    assert {years["smith2020"], years["smith2020b"]} == {"2020a", "2020b"}
    p = "".join(s.text for s in eng.cite(Cite(["knuth", "conf"], "p", "e.g.", "p. 3")))
    assert p == "(e.g. Knuth, 1986; van der Berg et al., 2019, p. 3)"
    t = "".join(s.text for s in eng.cite(Cite(["knuth"], "t", "cf.", "ch. 2")))
    assert t == "Knuth (cf. 1986, ch. 2)"
    cite = "".join(s.text for s in eng.cite(Cite(["knuth"], "cite")))
    assert cite == "(Knuth, 1986)"  # \cite is textual only with natbib
    nat = CitationEngine(doc_with(["knuth"], bib_style="apalike", natbib=True), entries=entries())
    assert "".join(s.text for s in nat.cite(Cite(["knuth"], "cite"))) == "Knuth (1986)"
    yp = "".join(s.text for s in eng.cite(Cite(["knuth", "x"], "yearpar", post="p. 1")))
    assert yp == "(1986; ?, p. 1)"
    assert "".join(s.text for s in eng.cite(Cite(["knuth"], "t_noparen"))) == "Knuth 1986"
    assert "".join(s.text for s in eng.cite(Cite(["knuth"], "num"))) == str(
        eng.recs["knuth"].number
    )
    assert "".join(s.text for s in eng.cite(Cite(["knuth"], "p_noparen"))) == "Knuth, 1986"
    two = CitationEngine(doc_with(["smith2020"], bib_style="apa"), entries=entries())
    assert two.cite(Cite(["smith2020"], "p"))[1].text == "Smith & Doe, 2020"
    bl = CitationEngine(doc_with(["knuth"], biblatex_style="authoryear"), entries=entries())
    assert "".join(s.text for s in bl.cite(Cite(["knuth"], "cite"))) == "Knuth 1986"


def test_nocite_all_and_sorting():
    doc = doc_with(["web"], nocite_all=True, bib_style="plain")
    eng = CitationEngine(doc, entries=entries())
    assert len(eng.order) == 12 and eng.sorted


def _txt(inl) -> str:
    return "".join(x.text if isinstance(x, Text) else x.children[0].text for x in inl)


def test_reference_formats():
    e = entries()
    apa = {k: _txt(format_apa(v, v.year or "n.d.")) for k, v in e.items()}
    assert apa["smith2020"].startswith("Smith, J., & Doe, J. A. (2020). A GPU study of things.")
    assert "Journal of Tests, 3(2), 10–20." in apa["smith2020"]
    assert "https://doi.org/10.1/abc" in apa["smith2020"]
    assert "(3rd ed.)" in apa["knuth"]
    assert "In O. Ed & T. Ed (Eds.), Proc. Conf (pp. 1–2)" in apa["conf"]
    assert "[Doctoral dissertation, MIT]" in apa["thesis"]
    assert "[Master's thesis, U]" in apa["ms"]
    assert "World Health Organization. (2015). Report (Report No. 7). WHO." in apa["tr"]
    assert "Online. Accessed. https://ex.org" in apa["web"]
    assert apa["conf"].startswith("van der Berg, H., Li, X., et al.")
    assert apa["nodate"].startswith("Jr, F., Last.")  # BibTeX "von Last, Jr, First" form
    ieee = {k: _txt(format_ieee(v)) for k, v in e.items()}
    assert ieee["smith2020"].startswith("J. Smith and J. A. Doe, “A GPU study of things,” ")
    assert "vol. 3, no. 2, pp. 10–20, Mar. 2020. doi: 10.1/abc" in ieee["smith2020"]
    assert "Reading: AW, 1986." in ieee["knuth"] and "3rd ed." in ieee["knuth"]
    assert "in Proc. Conf, 2019, pp. 1–2." in ieee["conf"]
    assert "Ph.D. dissertation, MIT, 2010." in ieee["thesis"]
    assert "M.S. thesis" in ieee["ms"]
    assert "WHO, Tech. Rep. 7, 2015." in ieee["tr"]
    assert "[Online]. Available: https://ex.org" in ieee["web"]
    assert ieee["many"].startswith("A. A et al.")
    assert "F. E, Ed. 2001, p. 5." in ieee["coll"]
    assert any(isinstance(x, Link) for x in format_ieee(e["web"]))


def test_short_authors():
    e = entries()
    assert short_authors(e["smith2020"].persons()) == "Smith and Doe"
    assert short_authors(e["many"].persons()) == "A et al."
    assert short_authors([]) == ""


def test_items_engine():
    items = [
        BibItem("a", "", [Text("First.")]),
        BibItem("b", "Smith(2020)", [Text("Second.")]),
        BibItem("c", "Lab", [Text("Third.")]),
    ]
    eng = CitationEngine(doc_with(["a", "zz"]), items=items)
    assert [r.label for r in eng.records()] == ["[1]", "[2]", "[Lab]"]
    ay = CitationEngine(
        doc_with(["b"], bib_style="plainnat"), items=[BibItem("b", "Smith(2020)", [Text("S")])]
    )
    assert ay.family == "authoryear" and ay.recs["b"].auth == "Smith"
    mixed = CitationEngine(doc_with([], bib_style="plainnat"), items=items)
    assert mixed.family == "numeric"


def test_word_sources():
    e = entries()
    xml = sources_part(list(e.values()), numeric=False)
    root = omml_root(xml.split("\n", 1)[1])
    assert root is not None and "APASixthEdition" in xml
    assert "IEEE2006" in sources_part([], numeric=True)
    tr = source_xml(e["tr"])
    assert "<b:Corporate>World Health Organization</b:Corporate>" in tr
    assert "<b:SourceType>Report</b:SourceType>" in tr
    conf = source_xml(e["conf"])
    assert "<b:ConferenceName>Proc. Conf</b:ConferenceName>" in conf and "<b:Editor>" in conf
    assert "<b:BookTitle>Book</b:BookTitle>" in source_xml(e["coll"])
    assert "<b:ThesisType>PhD thesis</b:ThesisType>" in source_xml(e["thesis"])
    assert "<b:SourceType>Misc</b:SourceType>" in source_xml(e["web"])
    assert "Author" not in source_xml(e["web"])
    assert "{ABC}" in item_props("{ABC}")
    assert source_xml(e["smith2020"]) == source_xml(parse_bibtex(BIB)["smith2020"])  # stable guid


def test_reader_to_engine_integration():
    doc = LatexReader(r"\citep{knuth}\bibliographystyle{unsrt}").read()
    eng = CitationEngine(doc, entries=entries())
    assert eng.order == ["knuth"]
