"""Neutral trees -> schema Candidates (no macOS needed)."""
from fastcu.schema import KINDS, TIERS, validate
from fastcu.mac import convert as C

from mac_fixtures import (INSTALLED, RUNNING, TABS, WINDOW_TITLE, FOCUSED, el, mi, sep, top,
                          safari_menubar, safari_window)


def _menu(**kw):
    cands, extras, stats = C.menu_candidates(safari_menubar(), "Safari", "com.apple.Safari", **kw)
    return {c.text: c for c in cands}, extras, stats, cands


def test_slug_and_ids():
    assert C.slug("New Private Window") == "new_private_window"
    assert C.slug("Print…") == "print" and C.slug("  Zoom In (+) ") == "zoom_in"
    assert C.slug("新規タブ") == "新規タブ"      # other scripts survive
    assert C.slug("…") == "" and len(C.slug("x" * 100)) == 48
    ids = C.Ids()
    assert [ids.unique("a"), ids.unique("a"), ids.unique("a")] == ["a", "a-2", "a-3"]
    assert [ids.numbered("el:ok"), ids.numbered("el:ok")] == ["el:ok-1", "el:ok-2"]
    assert C.Ids().unique("@none") == "@none-2"                                   # reserved ids


def test_default_tier():
    assert C.default_tier("app", "Delete Everything") == "look"
    assert C.default_tier("tab", "Send money") == "look"
    for label in ("Send", "Delete", "Erase All Content", "Empty Trash", "Pay Now", "Post",
                  "Publish…", "End Meeting for All", "empty   trash"):
        assert C.default_tier("element", label) == "final", label
    for label in ("Sent", "Show Deleted Items", "Postpone", "Payment Methods", "Compose",
                  "Resend code later"):
        assert C.default_tier("menu", label) == "change", label


def test_menu_paths_shortcuts_and_ids():
    by, extras, stats, cands = _menu()
    assert by["File > New Window"].detail == "cmd-N"
    assert by["File > New Private Window"].detail == "cmd-shift-N"
    assert by["File > New Window"].id == "menu:safari.file.new_window"
    assert by["File > New Window"].kind == "menu" and by["File > New Window"].app == "Safari"
    assert by["Safari > Settings…"].detail == "cmd-," and by["Safari > Hide Others"].detail == "cmd-opt-H"
    assert by["Edit > Emoji & Symbols"].detail == "ctrl-cmd-space"
    assert by["View > Enter Full Screen"].detail == "ctrl-cmd-F"
    assert by["File > Export as PDF…"].detail == ""
    # nested submenus, two and three levels deep
    assert by["Edit > Find > Find Next"].detail == "cmd-G"
    assert by["File > Share > More > Edit Extensions…"].id == "menu:safari.file.share.more.edit_extensions"
    # submenu headings are not commands
    assert "File > Share" not in by and "Edit > Find" not in by
    assert extras[by["File > New Window"].id]["enabled"] is True
    assert extras[by["File > New Window"].id]["bundle_id"] == "com.apple.Safari"
    assert extras[by["File > New Private Window"].id]["cmd_modifiers"] == 1
    assert stats["tops"] == ["Apple", "Safari", "File", "Edit", "View", "History", "Window", "Help"]
    assert len({c.id for c in cands}) == len(cands)


def test_menu_skips_separators_disabled_and_recent_items():
    by, extras, stats, cands = _menu()
    assert all(c.text.split(" > ")[-1] for c in cands)
    assert stats["separators"] > 10
    for gone in ("Edit > Undo", "Edit > Cut", "File > Save As…", "Safari > Show All",
                 "Edit > Find > Use Selection for Find", "Window > Move Tab to New Window",
                 "File > Open Recent > Clear Menu"):
        assert gone not in by
    assert stats["disabled_skipped"] == 8
    # Apple menu: commands kept under a stable id, Recent Items dropped whole
    assert by["Apple > Lock Screen"].id == "menu:apple.lock_screen"
    assert by["Apple > Lock Screen"].app == "" and by["Apple > Lock Screen"].detail == "ctrl-cmd-Q"
    assert by["Apple > Force Quit…"].detail == "cmd-opt-esc"
    assert not any("Recent Items" in t or "Tax return" in t for t in by)
    assert stats["recent_items_skipped"] == 6
    assert stats["unpopulated_submenus"] == ["Safari > Services"]
    assert stats["unread"] == 1


def test_menu_keep_disabled_and_duplicate_titles():
    by, extras, stats, cands = _menu(keep_disabled=True)
    assert stats["disabled_skipped"] == 0
    assert extras[by["Edit > Undo"].id]["enabled"] is False
    assert "File > Open Recent > Clear Menu" in by
    assert not any("Recent Items" in t for t in by)                 # still never kept
    dup = [c for c in cands if c.text == "View > Show Sidebar"]
    assert [c.id for c in dup] == ["menu:safari.view.show_sidebar", "menu:safari.view.show_sidebar-2"]
    assert [c.detail for c in dup] == ["cmd-shift-L", ""]


def test_menu_tiers_sections_and_marks():
    by, extras, _, _ = _menu()
    assert by["Edit > Delete"].tier == "final" and by["Edit > Copy"].tier == "change"
    win = {t: extras[c.id] for t, c in by.items() if t.startswith("Window > ")}
    assert win["Window > Minimize"]["last_section"] is False
    assert win["Window > Bring All to Front"]["last_section"] is False
    assert win["Window > Hacker News"]["last_section"] is True
    assert win["Window > " + WINDOW_TITLE]["checked"] is True
    assert extras[by["Help > Safari Help"].id]["last_section"] is False   # single group: no flag


def test_menu_handles_odd_trees():
    assert C.menu_candidates(None, "X")[0] == []
    assert C.menu_candidates({"role": "AXMenuBar"}, "X")[0] == []
    # menu items directly under the bar item (no AXMenu in between), and a nameless app
    bar = {"role": "AXMenuBar", "children": [top("Apple", []), {
        "role": "AXMenuBarItem", "title": "Go", "children": [mi("Home", "H", 1), sep(), mi("Back")]}]}
    cands, _, _ = C.menu_candidates(bar, "")
    assert [(c.id, c.text) for c in cands] == [("menu:app.go.home", "Go > Home"), ("menu:app.go.back", "Go > Back")]


def _elements(**kw):
    cands, extras, stats = C.element_candidates(safari_window(), "Safari", **kw)
    return {(c.detail, c.text): c for c in cands}, extras, stats, cands


def test_elements_roles_and_labels():
    by, extras, stats, cands = _elements()
    # label order: title, description, help, [placeholder], value
    assert ("button", "Compose") in by and ("button", "Back") in by
    assert ("button", "Reload this page") in by and ("menu button", "Sidebar") in by
    assert ("pop-up button", "Zoom") in by                         # description beats value "100%"
    assert ("pop-up button", "Reader View") in by                  # value used when nothing else
    assert ("search field", "Search mail") in by and ("text area", "Message Body") in by
    assert ("text field", "Smart Search Field") in by
    assert ("text field", "sk_live_secret_value") in by
    assert ("checkbox", "Select all") in by and ("link", "Sent") in by
    assert ("button", "Close window") in by and ("button", "Full screen") in by
    assert ("button", "Older") in by                               # caption taken from its child
    assert ("tab", "Hacker News") in by and ("tab", "Budget 2026.xlsx - Google Sheets") in by
    assert ("button", "New Tab") in by
    ex = lambda role, text: extras[by[(role, text)].id]
    assert ex("search field", "Search mail")["label_source"] == "placeholder"
    assert ex("text field", "sk_live_secret_value")["label_source"] == "value"
    assert ex("text area", "Message Body")["label_source"] == "description"
    assert ex("button", "Older")["label_source"] == "child_text"
    assert ex("button", "Compose")["in_web"] is True and ex("button", "Back")["in_web"] is False
    assert ex("button", "Compose")["frame"] == [20, 170, 140, 50]
    assert ex("button", "Compose")["ax_role"] == "AXButton"
    assert ex("checkbox", "Select all")["state"] == 0
    assert ex("link", "Gmail")["url"].startswith("https://mail.google.com")
    assert ex("search field", "Search mail")["focused"] is True
    assert all(c.kind == "element" and c.app == "Safari" for c in cands)
    assert by[("button", "Compose")].id == "el:compose-1"
    assert len({c.id for c in cands}) == len(cands)


def test_elements_rows_dedupe_visibility_disabled():
    by, extras, stats, cands = _elements()
    rows = [c for c in cands if c.detail == "row"]
    assert [r.text for r in rows] == ["Stripe — Your invoice #4821-0093 is ready",
                                      "Mum — Dinner on Sunday?"]
    assert extras[rows[0].id]["label_source"] == "row_text"
    # the same button in every row is one candidate, counted
    archive = [c for c in cands if c.text == "Archive"]
    assert len(archive) == 1 and extras[archive[0].id]["duplicates"] == 1
    assert stats["duplicates"] == 2
    texts = {c.text for c in cands}
    assert "Terms" not in texts and "Hidden helper" not in texts and "old mail" not in texts
    assert stats["offscreen"] == 3
    assert "Forward" not in texts and "Discard draft" not in texts and stats["disabled_skipped"] == 2
    assert stats["unlabeled"] == 1
    assert "jane@example.com" not in texts                         # static text is not actionable
    assert by[("button", "Send")].tier == "final" and by[("button", "Delete")].tier == "final"
    assert by[("button", "Compose")].tier == "change"
    assert stats["kept"] == len(cands) == sum(stats["by_role"].values())


def test_elements_keep_disabled_cap_and_long_labels():
    by, extras, stats, cands = _elements(keep_disabled=True)
    assert extras[by[("button", "Forward")].id]["enabled"] is False
    by, extras, stats, cands = _elements(max_elements=10)
    assert len(cands) == 10 and stats["dropped_by_cap"] > 0
    # the cap drops links and rows first, then web controls; app chrome survives
    assert all(not extras[c.id]["in_web"] for c in cands)
    assert ("button", "Back") in by and ("link", "Gmail") not in by
    order = [c.text for c in C.element_candidates(safari_window(), "Safari")[0]]
    assert [t for t in order if t in {c.text for c in cands}] == [c.text for c in cands]   # order kept
    long = el("AXWindow", [0, 0, 100, 100], children=[el("AXButton", [0, 0, 10, 10], title="x" * 300),
                                                       el("AXButton", [0, 0, 10, 10], title="…")])
    cands, extras, _ = C.element_candidates(long, "A")
    assert len(cands[0].text) == 80 and extras[cands[0].id]["label_truncated"] is True
    assert cands[0].id == "el:" + "x" * 40 + "-1"
    assert cands[1].id == "el:button-1"                             # nothing sluggable: role is used
    assert C.element_candidates(None, "A")[0] == []


def test_text_fields_inside_rows_are_not_separate_candidates():
    win = el("AXWindow", [0, 0, 500, 500], children=[el("AXOutline", [0, 0, 500, 500], children=[
        el("AXRow", [0, 0, 500, 20], children=[el("AXCell", [0, 0, 500, 20], children=[
            el("AXTextField", [0, 0, 400, 20], value="Budget.xlsx"),
            el("AXButton", [400, 0, 20, 20], description="Share")])])])])
    cands, extras, _ = C.element_candidates(win, "Finder")
    assert [(c.detail, c.text) for c in cands] == [("row", "Budget.xlsx"), ("button", "Share")]
    pw = el("AXWindow", [0, 0, 500, 500], children=[
        el("AXTextField", [0, 0, 100, 20], subrole="AXSecureTextField", value="••••")])
    cands, extras, _ = C.element_candidates(pw, "X")
    assert [(c.detail, c.text) for c in cands] == [("password field", "password field")]
    assert extras[cands[0].id]["label_source"] == "role"


def test_apps_tabs_system_candidates():
    cands, extras, stats = C.app_candidates(INSTALLED + [dict(INSTALLED[0])], RUNNING)
    assert [c.id for c in cands] == ["app:Safari", "app:Spotify", "app:Notes", "app:Terminal",
                                     "app:Google Chrome"]
    assert all(c.kind == "app" and c.tier == "look" and c.detail == "" for c in cands)
    assert extras["app:Safari"]["running"] is True and extras["app:Spotify"]["running"] is False
    assert extras["app:Google Chrome"]["source"] == "running"       # running but not in the scan
    assert extras["app:Safari"]["bundle_id"] == "com.apple.Safari"
    assert "app:Dock" not in extras and stats["duplicates"] >= 1    # background-only apps left out

    cands, extras, _ = C.tab_candidates(TABS)
    assert [c.id for c in cands] == ["tab:1", "tab:2", "tab:3", "tab:4"]
    assert cands[0].text == WINDOW_TITLE and cands[0].detail == "mail.google.com"
    assert cands[0].app == "Safari" and cands[3].app == "Google Chrome" and cands[3].detail == ""
    assert extras["tab:2"]["url"] == "https://news.ycombinator.com/item?id=4821"
    assert extras["tab:1"]["active"] is True and all(c.tier == "look" for c in cands)
    assert C.tab_candidates([{"browser": "Arc", "title": "", "url": "https://a.example.org/x"}])[0][0].text == "a.example.org"

    cands, extras, _ = C.system_candidates()
    by = {c.id: c for c in cands}
    for need in ("sys:volume_up", "sys:volume_down", "sys:mute", "sys:brightness_up", "sys:dark_mode",
                 "sys:do_not_disturb", "sys:lock_screen", "sys:screenshot", "sys:mission_control",
                 "sys:show_desktop", "sys:spotlight", "sys:wifi", "sys:bluetooth",
                 "sys:sleep_display", "sys:empty_trash"):
        assert need in by, need
    assert by["sys:empty_trash"].tier == "final" and by["sys:shut_down"].tier == "final"
    assert by["sys:spotlight"].tier == "look" and by["sys:volume_up"].tier == "change"
    assert all(c.kind == "system" and c.tier in TIERS and c.app == "" for c in cands)
    assert len(by) == len(cands) >= 30


def test_focused_summary_never_uses_the_value():
    text, info = C.focused_summary(FOCUSED)
    assert text == "search field: Search mail" and "invoice" not in str(info)
    assert C.focused_summary({"role": "AXTextArea", "value": "secret"})[0] == "text area"
    assert C.focused_summary({"role": "AXWebArea"})[0] == "web page"
    assert C.focused_summary({"role": "AXSplitGroup"})[0] == "split group"
    assert C.focused_summary(None) == ("", {})


def test_build_context_is_a_valid_schema_context():
    ids = C.Ids()
    groups = [C.menu_candidates(safari_menubar(), "Safari", "com.apple.Safari", ids=ids)[:2],
              C.element_candidates(safari_window(), "Safari", ids=ids)[:2],
              C.tab_candidates(TABS, ids=ids)[:2],
              C.app_candidates(INSTALLED, RUNNING, ids=ids)[:2],
              C.system_candidates(ids=ids)[:2]]
    ctx, extras = C.build_context("mac-safari-1", "Safari", WINDOW_TITLE, "search field", groups)
    assert validate([], {ctx.id: ctx}) == []
    assert ctx.source == "mac_capture" and set(extras) == {c.id for c in ctx.candidates}
    assert set(C.counts_by_kind(ctx.candidates)) == {"menu", "element", "tab", "app", "system"}
    assert all(c.kind in KINDS for c in ctx.candidates)
    assert all(isinstance(c.render(), str) for c in ctx.candidates)
    try:
        C.build_context("x", "A", "", "", [groups[0], groups[0]])
        raise AssertionError("duplicate ids must be refused")
    except ValueError:
        pass
