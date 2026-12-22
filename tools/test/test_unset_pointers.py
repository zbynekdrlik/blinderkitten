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
