"""RC-REPO lane B8: the v1 shell keeps working when a read fails (#2130 #2143)."""
from __future__ import annotations

from revenuechaser.app import dashboard
from revenuechaser.core.tests.test_watchlist_ui_pr4 import _node


def test_a_failed_lists_read_is_said_and_tried_again_on_the_next_open():
    """#2130: the menu leaves "Reading the lists…" when the read fails, and the next open reads again."""
    got = _node(r"""
      var a = new El({'data-rc-watch-menu': '', 'data-ticker': 'NVDA'});
      BUTTONS = [a];
      ANSWERS['/api/watchlists'] = {ok: false, error: 'restarting'};
      rcWatchInit('leaps').then(function(){
        click(a);                        // the open reads again; that read fails too
        var menu = BYID['rc-watch-menu'];
        setTimeout(function(){
          var first = menu.innerHTML;
          key('Escape');
          ANSWERS['/api/watchlists'] = LISTS;
          click(a);                      // the next open reads again, and this read answers
          setTimeout(function(){
            var reads = calls.filter(function(c){ return c.url === '/api/watchlists'; }).length;
            console.log(JSON.stringify({first: first, after: menu.innerHTML, reads: reads}));
          }, 20);
        }, 20);
      });
    """)
    assert "could not be read" in got["first"] and "Reading the lists" not in got["first"]
    assert got["reads"] == 3
    assert 'data-rc-wm-list="jobs.option"' in got["after"]


def test_the_financials_refresh_shows_an_error_answer_in_the_frame():
    """#2143: a 400 or 500 from the Refresh fetch is loaded into the frame, not the old cached board."""
    html = dashboard.app.test_client().get("/").get_data(as_text=True)
    body = html[html.index("function refreshTab("):]
    fin = body[body.index("ACTIVE==='module_financials'"):body.index("ACTIVE==='module_oipd'")]
    ok = fin.index("if(!r.ok)")
    assert fin.index("fetch(url") < ok < fin.index("f.getAttribute('data-src') + '?t='")
    assert "f.setAttribute('src', url)" in fin[ok:ok + 80]
