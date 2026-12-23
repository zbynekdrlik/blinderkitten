import unset_pointers as u

HEADER = "class A {\n    BoolParameter* mode;\n    IntParameter* id = nullptr;\n    IntParameter* other;\n    void f(Parameter* p);\n};\n"
SOURCE = "void A::onContainerParameterChangedInternal(Parameter* p) {\n    if (p == mode) { f(p); }\n    if (p == id) {}\n}\nvoid A::f(Parameter* p) { other->x(); }\n"


def test_finds_members_a_callback_compares_with():
    assert u.unset(HEADER, SOURCE) == ["mode"]


def test_fix_sets_only_those():
    out = u.fixed(HEADER, ["mode"])
    assert "BoolParameter* mode = nullptr;" in out and "IntParameter* other;" in out
    assert u.unset(out, SOURCE) == []


def test_exit_code(tmp_path):
    (tmp_path / "A.h").write_text(HEADER)
    (tmp_path / "A.cpp").write_text(SOURCE)
    assert u.main([str(tmp_path)]) == 1
    assert u.main([str(tmp_path), "--fix"]) == 0
    assert u.main([str(tmp_path)]) == 0


def test_several_members_on_one_line():
    header = "class A {\n    Trigger *save, *load = nullptr, *send;\n};\n"
    source = "void A::onContainerTriggerTriggered(Trigger* t) { if (t == save || t == load) {} else if (t == send) {} }\n"
    assert u.unset(header, source) == ["save", "send"]
    out = u.fixed(header, ["save", "send"])
    assert "Trigger *save = nullptr, *load = nullptr, *send = nullptr;" in out


def test_class_without_a_source_file(tmp_path):
    head = tmp_path / "B.h"
    head.write_text("class B {\n    void onContainerParameterChanged(Parameter* p) override { if (p == port) {} }\n    IntParameter* port;\n};\n")
    assert u.main([str(tmp_path)]) == 1
    assert u.main([str(tmp_path), "--fix"]) == 0
    assert "port = nullptr;" in head.read_text()


def test_every_on_callback_counts():
    source = "void A::onExternalParameterValueChanged(Parameter* p) { if (p == mode) {} }\n"
    assert u.unset(HEADER, source) == ["mode"]


def test_const_members_start_values_with_brackets_and_comments_in_the_list():
    header = "class A {\n    const Foo* c;\n    Foo *a = new Foo(1, 2), *b;\n    Foo *d, // first\n        *e;\n};\n"
    source = "void A::onX(Foo* p) { if (p == a || p == b || p == c || p == d || p == e) {} }\n"
    assert u.unset(header, source) == ["c", "b", "d", "e"]
    out = u.fixed(header, ["c", "b", "d", "e"])
    assert out.count("= nullptr") == 4 and "*a = new Foo(1, 2), *b = nullptr;" in out and "*d = nullptr, // first" in out
