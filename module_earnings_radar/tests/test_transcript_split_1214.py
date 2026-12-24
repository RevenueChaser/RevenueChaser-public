"""The provider transcript's prepared / Q&A boundary and its management-only halves (#1214, #1868).

Shaped on the measured answer: `transcript` is a list of turns with `speaker`, `title`, `content`, `sentiment`; the
boundary is the first analyst turn, the hand-over to the questions or the first question the company reads out, and only
management's words count. Version 2 (#2298) answers the calls a reader marked wrong on 23 Dec 2026; the calls here are
made up after their shape.
"""
from revenuechaser.module_earnings_radar.rules import transcript_split


def turn(title, content, speaker="Someone", sentiment=0.0):
    return {"speaker": speaker, "title": title, "content": content, "sentiment": sentiment}


MEASURED_ORDER = [
    turn("Operator", "Good morning. After the remarks there will be a question-and-answer session."),
    turn("Vice President of Investor Relations", "This call contains forward-looking statements. Welcome."),
    turn("CEO", "We delivered a strong quarter."),
    turn("CFO", "Revenue grew and margins held. Our forward-looking statements are in the release."),
    turn("Operator", "We will now open the line for questions."),
    turn("Analyst", "Can you unpack the guidance assumption? It could be uncertain."),
    turn("CEO", "It assumes no change in pricing."),
]


def halves(turns):
    return transcript_split.management_halves(turns)


def test_only_management_words_are_kept_on_either_side():
    prepared, qa, meta = halves(MEASURED_ORDER)
    assert "We delivered a strong quarter." in prepared and "Revenue grew and margins held." in prepared
    assert qa == "It assumes no change in pricing."               # the analyst's "could be uncertain" is not management's
    assert "Welcome" not in prepared and "open the line" not in prepared
    assert meta == {"boundary": 4, "split": "cue", "turns": 7}


def test_safe_harbor_sentences_are_dropped_and_the_rest_of_the_turn_kept():
    prepared, _, _ = halves(MEASURED_ORDER)
    assert "forward-looking" not in prepared


def test_the_operators_opening_agenda_is_not_the_hand_over():
    """AAP, 7 Dec 2026: the first operator turn names the Q&A session; only a hand-over after management spoke counts."""
    agenda = turn("Operator", "Good morning. We will begin the question-and-answer session after the remarks.")
    _, _, meta = halves([agenda, *MEASURED_ORDER[1:]])
    assert meta["boundary"] == 4


def test_a_moderator_read_call_splits_at_the_hand_over():
    """ODC, 7 Dec 2026: no analyst title at all; the moderator reads the questions."""
    turns = [turn("Chairman and CEO", "A record year."), turn("Moderator", "Let us take our first question."),
             turn("Chairman and CEO", "Margins may soften.")]
    prepared, qa, meta = halves(turns)
    assert (prepared, qa) == ("A record year.", "Margins may soften.")
    assert meta["split"] == "cue" and meta["boundary"] == 1


def test_a_call_with_no_boundary_has_no_qa_half():
    turns = [t for t in MEASURED_ORDER if t["title"] not in ("Analyst", "Operator")]
    prepared, qa, meta = halves(turns)
    assert prepared is not None and qa is None and meta["split"] == "none"


def test_a_qa_only_call_has_no_prepared_half():
    """CPB, 7 Dec 2026: the prepared remarks were posted separately; the call opens on the questions."""
    turns = [turn("Operator", "Welcome."), turn("Analyst", "First question?"), turn("CFO", "Answer.")]
    prepared, qa, _ = halves(turns)
    assert prepared is None and qa == "Answer."


def test_no_transcript_at_all_leaves_both_halves_none():
    for empty in (None, [], [{"not": "a turn"}]):
        prepared, qa, _ = halves(empty)
        assert (prepared, qa) == (None, None)


def test_roles_are_read_off_the_title():
    assert transcript_split.role("Analyst (Evercore)") == "analyst"
    assert transcript_split.role("Operator") == transcript_split.role("Moderator") == "operator"
    assert transcript_split.role("Head of Investor Relations") == "ir"
    assert transcript_split.role("Executive Vice President & Chief Financial Officer") == "management"


def test_an_analyst_title_is_matched_however_the_provider_spells_it():
    for title in ("Analyst", "analyst", " Analysts ", "Analyst - Some Bank"):
        assert transcript_split.is_analyst(title) is True
    for title in ("CEO", "Operator", "Vice President of Investor Relations", "", None):
        assert transcript_split.is_analyst(title) is False


ANSWER = "We see steady demand across every region and we keep our plan for the year as it was given in the release today."
REMARKS = " ".join([ANSWER] * 4)


def test_a_question_the_host_reads_out_starts_the_questions():
    """COIN 2025Q2: investor relations reads shareholders' questions long before the first analyst is on the line."""
    turns = [turn("Operator", "Welcome."), turn("Vice President, Investor Relations", "Welcome to the call."),
             turn("CEO", REMARKS), turn("CFO", REMARKS),
             turn("Vice President, Investor Relations",
                  "We start with a question from our shareholders. When will you launch in more countries this year?"),
             turn("CEO", ANSWER), turn("Operator", "Our next question comes from Bob."), turn("Analyst", "Hi."),
             turn("CFO", ANSWER)]
    _, qa, meta = halves(turns)
    assert (meta["boundary"], meta["split"]) == (4, "read")
    assert qa.count(ANSWER) == 2
    turns[4] = turn("Investor Relations", "Operator, could we have the first question, please?")
    assert halves(turns)[2]["boundary"] == 7                        # moving the call along is no question


def test_an_unnamed_role_that_opens_the_call_is_the_host_everywhere():
    """PLTR 2024Q1: a member of the finance team hosts, so neither the opening nor the questions read out are
    management's words."""
    host = "Ana Host"
    turns = [turn("Finance Team", "Good day. We will make forward-looking statements today. " + "Thank you all. " * 20, host),
             turn("Chief Technology Officer", REMARKS, "T"), turn("Chief Executive Officer", REMARKS, "E"),
             turn("Finance Team", "Thanks. A shareholder question first. How do you think about growth in Europe?", host),
             turn("Chief Technology Officer", ANSWER, "T"), turn("Analyst", "And the margin?", "Bob"),
             turn("Chief Executive Officer", ANSWER, "E"),
             turn("Finance Team", "Before we close, " + "a word of thanks to all of you. " * 5, host)]
    prepared, qa, meta = halves(turns)
    assert transcript_split.roles(turns) == ["ir", "management", "management", "ir", "management", "analyst",
                                             "management", "ir"]
    assert meta["boundary"] == 3
    assert "Thank you all" not in prepared and "word of thanks" not in qa


def test_a_chief_who_reads_the_safe_harbor_text_stays_management():
    turns = [turn("CFO", "We will make forward-looking statements. Now to the numbers.", "F"), turn("CEO", REMARKS, "E"),
             turn("Analyst", "Why?", "Bob"), turn("CFO", ANSWER, "F")]
    assert transcript_split.roles(turns)[0] == "management"
    assert halves(turns)[0].startswith("Now to the numbers.")


def test_a_manager_with_remarks_of_their_own_is_no_host():
    turns = [turn("Vice President of Finance", "This call has forward-looking statements. Welcome.", "V"),
             turn("Vice President of Finance", "Revenue rose. " * 120, "V"), turn("Analyst", "Why?", "Bob")]
    assert transcript_split.roles(turns)[:2] == ["management", "management"]


def test_a_manager_who_speaks_after_the_first_remarks_is_no_host():
    turns = [turn("CEO", REMARKS, "E"),
             turn("Executive Vice President, Downstream", "Forward-looking statements apply. Costs fell.", "D"),
             turn("Analyst", "Why?", "Bob")]
    assert transcript_split.roles(turns)[1] == "management"


def test_a_company_host_titled_moderator_is_investor_relations_and_the_operator_is_not():
    """KLAC 2024Q2: the company's own host is titled Moderator beside the telephone operator."""
    turns = [turn("Operator", "Welcome, your lines are muted.", "Operator"),
             turn("Moderator", "Joining me on the call are our CEO and our CFO.", "Kevin Host"), turn("CEO", REMARKS, "E"),
             turn("Moderator", "Operator, please go ahead with the first question.", "Kevin Host"),
             turn("Operator", "Our first question comes from Bob.", "Operator"), turn("Analyst", "Why?", "Bob")]
    assert transcript_split.roles(turns) == ["operator", "ir", "management", "ir", "operator", "analyst"]
    assert halves(turns)[2]["boundary"] == 3


def test_a_hand_over_with_the_question_glued_to_it_is_where_the_questions_begin():
    """TXN 2025Q1: one turn titled Operator holds the hand-over and the first analyst's whole question."""
    glued = ("Our first question comes from Bob Smith. Hi, thanks for taking my question, and well done on the quarter. "
             "How do you think about orders in the second half, and what does it mean for the factories?")
    turns = [turn("Operator", "Welcome."), turn("CFO", REMARKS), turn("Operator", glued), turn("CEO", ANSWER)]
    prepared, qa, meta = halves(turns)
    assert (prepared, qa, meta["boundary"]) == (REMARKS, ANSWER, 2)
    assert transcript_split.roles(turns)[2] == "analyst"


def test_a_question_under_a_managers_title_is_the_analysts():
    """D 2025Q1: after the operator announced the next question, the analyst's words stand under the CEO's title."""
    asked = "Good morning, everyone, and thank you for the time. " * 2 + "How should we think about the cost of the project?"
    turns = [turn("CEO", REMARKS, "E"), turn("Operator", "Our first question comes from Ann."), turn("Analyst", "Why?", "Ann"),
             turn("CEO", ANSWER, "E"), turn("Operator", "The next question comes from Steve."), turn("CEO", asked, "E"),
             turn("CEO", ANSWER, "E")]
    assert transcript_split.roles(turns)[5:] == ["analyst", "management"]
    assert "cost of the project" not in halves(turns)[1]


def test_an_answer_that_ends_without_a_question_stays_management():
    turns = [turn("CEO", REMARKS), turn("Operator", "The next question comes from Steve."), turn("CEO", ANSWER),
             turn("CFO", ANSWER)]
    assert transcript_split.roles(turns)[2] == "management"


def test_a_manager_who_reads_a_shareholders_question_to_a_colleague_starts_the_questions():
    read_out = "Our first question comes from a shareholder. When do you expect the first satellite to be in orbit?"
    turns = [turn("CEO", REMARKS, "E"), turn("Vice President, Strategy", read_out, "S"), turn("CEO", ANSWER, "E")]
    assert halves(turns)[2]["boundary"] == 1


def test_a_call_that_opens_on_the_first_question_needs_no_remarks():
    turns = [turn("Operator", "Welcome. Our first question comes from Bob."), turn("CEO", ANSWER)]
    prepared, qa, _ = halves(turns)
    assert prepared is None and qa == ANSWER


def test_a_title_that_names_investor_relations_wins_over_the_other_words_in_it():
    for title in ("Director of Investor Relations / Moderator", "VP, IR", "IR Officer", "Head of Shareholder Relations",
                  "Manager, Investor Communications", "Vice President, Market Intelligence, Investor and Public Relations"):
        assert transcript_split.role(title) == "ir", title
    for title in ("Air Director", "Vice President of Communications", "CIRO"):
        assert transcript_split.role(title) == "management", title


def test_a_manager_who_opens_the_call_and_answers_analysts_is_no_host():
    opening = "Joining me today is our chief executive. We will make forward-looking statements."
    turns = [turn("Executive Vice President", opening, "Jim"), turn("CEO", REMARKS, "E"),
             turn("Operator", "Our first question comes from Bob."), turn("Analyst", "Why?", "Bob"),
             turn("Executive Vice President", ANSWER, "Jim")]
    assert transcript_split.roles(turns)[0] == transcript_split.roles(turns)[4] == "management"
    assert halves(turns)[1] == ANSWER


def test_a_question_that_leads_over_to_a_speech_starts_no_questions():
    lead = "Before Jim goes on, a question many of you sent in: what do the new tariffs mean for our margins next year?"
    turns = [turn("CEO", REMARKS), turn("Investor Relations", lead), turn("CFO", ANSWER * 25),
             turn("Operator", "Please go ahead."), turn("Analyst", "Why?"), turn("CEO", ANSWER)]
    assert halves(turns)[2]["boundary"] == 4
    turns[2] = turn("CFO", ANSWER)                                 # an answer, not a speech: the question was one
    assert halves(turns)[2]["boundary"] == 1
    turns[1] = turn("Investor Relations", "After Luca we will open the line for questions.")
    assert halves(turns)[2]["boundary"] == 4                        # an agenda is no hand-over


def test_a_manager_who_passes_the_word_to_a_colleague_by_name_is_no_analyst():
    passed = ANSWER + " Jim, do you want to add anything on the buyback side?"
    turns = [turn("CEO", REMARKS, "Eve Boss"), turn("Operator", "The next question comes from Carl."),
             turn("CEO", passed, "Eve Boss"), turn("CFO", ANSWER, "Jim Numbers")]
    assert transcript_split.roles(turns)[2] == "management"
    turns[3] = turn("CFO", ANSWER, "Kay Numbers")                   # nobody called Jim answers: these are asked words
    assert transcript_split.roles(turns)[2] == "analyst"
    turns[2:] = [turn("CEO", ANSWER + " Eve, how do you see the cost of the project?", "Eve Boss"),
                 turn("CEO", ANSWER, "Eve Boss")]                    # nobody calls themselves by name
    assert transcript_split.roles(turns)[2] == "analyst"


def test_an_operator_who_checks_the_line_or_reads_a_question_out_stays_operator():
    for said in ("Our next question comes from Carl Day. Hello Carl, is it possible that you have your line on mute?",
                 "Our next question comes from the web. What do you expect for the margin in the second half of the year?"):
        turns = [turn("CEO", REMARKS), turn("Operator", said), turn("CEO", ANSWER)]
        assert transcript_split.roles(turns)[1] == "operator", said


def test_a_question_in_reported_speech_starts_the_questions():
    said = "We go to the questions submitted by our shareholders. The first one asks about the timing of the launch."
    turns = [turn("CEO", REMARKS), turn("Investor Relations", said), turn("CEO", ANSWER), turn("Analyst", "Why?")]
    assert halves(turns)[2]["boundary"] == 1


def test_a_manager_who_reads_and_answers_the_first_question_in_one_turn_starts_the_questions():
    said = ("We have a few questions submitted by our shareholders. The first question: when do you expect the satellites "
            "to be in service? " + ANSWER * 10)
    turns = [turn("CEO", REMARKS, "E"), turn("CFO", said, "F"), turn("Operator", "Our first question comes from Bob."),
             turn("Analyst", "Why?"), turn("CEO", ANSWER, "E")]
    assert halves(turns)[2]["boundary"] == 1


def test_a_bare_host_is_the_operator_only_when_they_speak_of_the_telephone():
    phone = [turn("Host", "Welcome. To ask a question, press star one.", "Host"), turn("CEO", REMARKS)]
    company = [turn("Host", "Welcome to our call.", "Ann"), turn("CEO", REMARKS)]
    assert (transcript_split.roles(phone)[0], transcript_split.roles(company)[0]) == ("operator", "ir")


def test_a_hand_over_that_is_mostly_the_operators_stays_operator():
    said = ("Thank you. We will now begin the question session, please limit yourselves to one question each and one follow-up "
            "so that everybody gets a turn. The first question comes from Bob. Hi, how are orders in the second half?")
    turns = [turn("CEO", REMARKS), turn("Operator", said), turn("CEO", ANSWER)]
    assert transcript_split.roles(turns)[1] == "operator" and halves(turns)[2]["boundary"] == 1


def test_a_hosts_farewell_after_the_last_analyst_keeps_them_the_host():
    turns = [turn("Vice President of Communications", "Joining me today is our CEO.", "Kim Host"), turn("CEO", REMARKS, "E"),
             turn("Analyst", "Why?", "Bob"), turn("CEO", ANSWER, "E"), turn("Analyst", "Great, that is helpful.", "Bob"),
             turn("Vice President of Communications", "Thank you all for your time and your interest. " * 4, "Kim Host")]
    assert [transcript_split.roles(turns)[i] for i in (0, 5)] == ["ir", "ir"]


def test_a_speech_that_mentions_the_first_question_investors_ask_stays_remarks():
    speech = ANSWER * 10 + " The first question we get from investors is about margins. Where do margins go from here on?"
    turns = [turn("CEO", REMARKS, "E"), turn("CFO", speech, "F"), turn("Operator", "Our first question comes from Bob."),
             turn("Analyst", "Why?", "Bob"), turn("CEO", ANSWER, "E")]
    assert halves(turns)[2]["boundary"] == 2


def test_a_long_first_answer_is_still_an_answer_when_the_host_reads_on():
    ask = "The next question from our shareholders is: when will the new model be on the road in more cities?"
    turns = [turn("CEO", REMARKS, "E"), turn("Investor Relations", ask, "Ann"), turn("CEO", ANSWER * 25, "E"),
             turn("Investor Relations", ask, "Ann"), turn("CEO", ANSWER, "E"), turn("Analyst", "Why?", "Bob")]
    assert halves(turns)[2]["boundary"] == 1


# The shapes that a reader found wrong in the rehearsal of 25 Dec 2026, on calls of the repair half.

HARBOR = "We will make forward-looking statements today and the risks are in our filings. "


def test_a_second_operator_who_reads_the_safe_harbor_text_is_the_companys_host():
    """FANG 2024Q4: a Moderator beside the Operator."""
    turns = [turn("Operator", "Welcome, your line is muted.", "Operator"), turn("Moderator", HARBOR * 3, "Adam Host"),
             turn("CEO", REMARKS, "E"), turn("Operator", "Our first question comes from Bob.", "Operator"),
             turn("Analyst", "Why?", "Bob")]
    assert transcript_split.roles(turns)[:2] == ["operator", "ir"]


def test_whoever_reads_the_disclaimer_in_the_opening_is_the_host_in_that_turn():
    """MS 2023Q3: also beside telephone words; the same title is the operator again when it calls who asks."""
    turns = [turn("Operator", "This call is being recorded. " + HARBOR, "Operator"), turn("CEO", REMARKS, "E"),
             turn("Operator", "Our first question comes from Bob.", "Operator"), turn("Analyst", "Why?", "Bob")]
    assert [transcript_split.roles(turns)[i] for i in (0, 2)] == ["ir", "operator"]
    turns[0] = turn("Operator", "This call is being recorded. Welcome to the third quarter call.", "Operator")
    assert transcript_split.roles(turns)[0] == "operator"


def test_a_long_safe_harbor_text_under_the_operators_title_is_the_hosts_in_that_turn_only():
    """FROG 2024Q4."""
    turns = [turn("Operator", HARBOR * 25, "Operator"), turn("CEO", REMARKS, "E"),
             turn("Operator", "Our first question comes from Bob.", "Operator"), turn("Analyst", "Why?", "Bob")]
    assert [transcript_split.roles(turns)[i] for i in (0, 2)] == ["ir", "operator"]


def test_a_long_opening_without_figures_is_still_an_opening_and_one_with_results_is_not():
    """OUST 2023Q4: a finance vice president opens with 454 words."""
    turns = [turn("Operator", "Welcome.", "Operator"), turn("VP of Strategic Finance and Treasurer", HARBOR * 35, "V"),
             turn("CEO", REMARKS, "E"), turn("Analyst", "Why?", "Bob")]
    assert transcript_split.roles(turns)[1] == "ir"
    turns[1] = turn("VP of Strategic Finance and Treasurer", HARBOR + "Revenue was $5 million, up 4%. " * 5, "V")
    assert transcript_split.roles(turns)[1] == "management"


def test_an_operator_of_a_live_meeting_is_the_companys_host():
    """TTE 2024Q4: nobody speaks of a telephone and nobody announces who asks."""
    turns = [turn("Operator", "Welcome to our meeting in London. We start with the strategy.", "O"), turn("CEO", REMARKS, "E"),
             turn("Analyst", "Why?", "Bob"), turn("CEO", ANSWER, "E"), turn("Operator", "Thank you all for coming.", "O")]
    assert [transcript_split.roles(turns)[i] for i in (0, 4)] == ["ir", "ir"]
    for said in ("Welcome to the third quarter earnings call.", "We will go first to Bob.", "Please go ahead, sir."):
        turns[0] = turn("Operator", said, "O")
        assert transcript_split.roles(turns)[0] == "operator", said


def test_a_follow_up_printed_under_the_operator_is_the_analysts():
    """GS 2025Q2."""
    turns = [turn("CEO", REMARKS), turn("Operator", "Our first question comes from Bob."), turn("Analyst", "Why?"),
             turn("CEO", ANSWER), turn("Operator", "And how much of that do you expect to keep next year?"),
             turn("CFO", ANSWER, "Jim Numbers")]
    assert transcript_split.roles(turns)[4] == "analyst"
    for said in ("This one came in over the web. How do you see prices in Europe over the coming quarters?",
                 "Thank you, Ann. Jim, is there anything you would add on the cost side?"):
        turns[4] = turn("Operator", said)
        assert transcript_split.roles(turns)[4] == "operator", said


def test_a_manager_who_puts_question_after_question_reads_out_what_was_sent_in():
    """FLNG 2024Q3: no analyst and no word of a hand-over."""
    ask = "Then somebody wonders about the ships. What do you expect for the rates in the winter?"
    turns = [turn("CEO", REMARKS, "E"), turn("CFO", REMARKS, "F"), turn("CEO", REMARKS, "E"), turn("CFO", ask, "F"),
             turn("CEO", ANSWER, "E"), turn("CFO", ask, "F"), turn("CEO", ANSWER, "E")]
    assert (halves(turns)[2]["boundary"], halves(turns)[2]["split"]) == (3, "read")
    assert halves(turns[:5])[2]["split"] == "none"                 # one question between colleagues is no round
    turns[4] = turn("CEO", ANSWER * 25, "E")
    assert halves(turns)[2]["split"] == "none"                     # a speech follows: the question led over to it


def test_a_private_investor_is_an_analyst():
    for title in ("Private Investor", "Individual Investor", "Shareholder"):
        assert transcript_split.role(title) == "analyst", title
    assert transcript_split.role("Head of Retail Investor Services") == "management"


def test_a_first_speaker_who_presents_colleagues_at_length_is_no_host():
    said = "With me today is our CFO. " + "We changed how we work with our customers in every region. " * 45
    turns = [turn("Operator", "Welcome to the earnings call.", "Operator"), turn("Executive", said, "Ann Lee"),
             turn("CFO", REMARKS, "F"), turn("Analyst", "Why?", "Bob"), turn("CFO", ANSWER, "F")]
    assert transcript_split.roles(turns)[1] == "management"


def test_the_companys_text_under_a_named_operator_is_one_turn_only():
    turns = [turn("Operator", HARBOR * 25, "Conference Operator"), turn("CEO", REMARKS, "E"),
             turn("Operator", "Our first question comes from Bob.", "Conference Operator"), turn("Analyst", "Why?", "Bob")]
    assert [transcript_split.roles(turns)[i] for i in (0, 2)] == ["ir", "operator"]


# The shapes that two readers found wrong in the second rehearsal of 25 Dec 2026.

ASKS = "Can you say how orders went in the last quarter?"
FREIGHT = "Margins were better because freight fell and the plants ran full through most of the summer months here. "


def test_a_host_under_the_operators_title_all_through_the_call():
    """TSLA 2024Q4, GTLB 2024Q3: the company's own voice opens, and nobody under that title speaks of the telephone."""
    turns = [turn("Operator", "I am joined by our CEO. We announced our results at three. " + HARBOR, "Operator"),
             turn("CEO", REMARKS, "E"), turn("Operator", "Our next question comes from Bob.", "Operator"),
             turn("Analyst", ASKS, "Bob"), turn("CEO", ANSWER, "E")]
    assert [transcript_split.roles(turns)[i] for i in (0, 2)] == ["ir", "ir"]
    turns[2] = turn("Operator", "Our next question comes from Bob. Your line is open.", "Operator")
    assert [transcript_split.roles(turns)[i] for i in (0, 2)] == ["ir", "operator"]


def test_a_host_printed_with_the_office_of_the_person_they_introduce():
    """URG 2024Q1."""
    opening = HARBOR + "I turn the call over to John Cash, our Chairman and CEO."
    turns = [turn("Operator", "Welcome, press star one.", "Operator"), turn("Chairman", opening, "Val Kay"),
             turn("CEO", REMARKS, "John Cash"), turn("Analyst", "Why?", "Bob")]
    assert transcript_split.roles(turns)[1] == "ir"
    for said in ("I turn the call over to our CFO, Al Numbers.", "As Chairman I am joined by our CEO, Ann.",
                 "This is John, the Chairman, and with me is our CFO."):
        turns[1] = turn("Chairman", HARBOR + said, "John Cash")
        assert transcript_split.roles(turns)[1] == "management", said


def test_a_managers_answer_printed_under_the_analyst_who_asked():
    """MET 2023Q4."""
    turns = [turn("CEO", REMARKS, "E"), turn("Operator", "Our first question comes from Bob.", "Operator"),
             turn("Analyst", ASKS, "Bob"), turn("Analyst", FREIGHT * 7, "Bob"), turn("Analyst", "Thanks.", "Bob")]
    assert transcript_split.roles(turns)[3] == "management"
    turns[3] = turn("Analyst", FREIGHT * 7 + ASKS, "Bob")
    assert transcript_split.roles(turns)[3] == "analyst"


def test_an_analysts_turn_that_repeats_the_managers_words_is_the_managers():
    """WDC 2024Q2, AMGN 2024Q4."""
    turns = [turn("CEO", REMARKS, "E"), turn("Operator", "Our first question comes from Bob.", "Operator"),
             turn("Analyst", ASKS, "Bob"), turn("CEO", FREIGHT, "E"),
             turn("Analyst", "So the plants ran full through most of the summer months here and we are glad about how that "
                  "went for all of us.", "Bob"), turn("CEO", "Thank you.", "E")]
    assert transcript_split.roles(turns)[4] == "management"
    for said in ("You said the plants ran full through most of the summer months here, and that explains a good part of it.",
                 "So the plants ran full through most of the summer months here. Got it, that is helpful. I will leave it there.",
                 "Okay. So the plants ran full through most of the summer months here, and I will pass that on to my team."):
        turns[4] = turn("Analyst", said, "Bob")
        assert transcript_split.roles(turns)[4] == "analyst", said


def test_a_managers_answer_printed_under_the_operator():
    """MDB 2024Q4."""
    turns = [turn("CEO", REMARKS, "E"), turn("Operator", "Our first question comes from Bob.", "Operator"),
             turn("Analyst", ASKS, "Bob"), turn("CEO", ANSWER, "E"), turn("Operator", FREIGHT * 3, "Operator"),
             turn("Analyst", ASKS, "Bob")]
    assert transcript_split.roles(turns)[4] == "management"
    for said in ("The next question comes from Al.", "Several more people are waiting. Next up we have Small Bank."):
        turns[4] = turn("Operator", "Thank you. " + FREIGHT * 2 + said, "Operator")
        assert transcript_split.roles(turns)[4] == "operator", said


def test_the_first_caller_announced_under_the_investor_relations_title():
    """BMY 2025Q1: every later caller is announced by the operator."""
    turns = [turn("Investor Relations", HARBOR, "Ann"), turn("CEO", REMARKS, "E"),
             turn("Investor Relations", "Our first question today comes from Bob at UBS. Please go ahead.", "Ann"),
             turn("Analyst", ASKS, "Bob"), turn("CEO", ANSWER, "E"),
             turn("Operator", "Our next question comes from Al.", "Operator")]
    assert transcript_split.roles(turns)[2] == "operator"
    assert transcript_split.roles(turns[:5])[2] == "ir"            # nobody else announces: the host does it
    turns[2] = turn("Investor Relations", "Thank you, Jim. That concludes our prepared remarks and we are happy to take your "
                    "questions. Our first question today comes from Bob at UBS.", "Ann")
    assert transcript_split.roles(turns)[2] == "ir"


def test_a_host_of_another_firm_who_asks_all_the_questions():
    """ASPI 2024Q4: the title names an office of the host's own firm."""
    def host(said):
        return turn("Host & CEO (Wall)", said, "Will")
    turns = [host("Welcome all, and over to Paul for the story."), turn("Chairman & CEO", REMARKS, "P"),
             host("Great. How far are you with the second plant in the south?"), turn("Chairman & CEO", ANSWER, "P"),
             host("And what does that mean for the cash you need next year?"), turn("Chairman & CEO", ANSWER, "P")]
    assert transcript_split.roles(turns)[2] == "ir"
    assert (halves(turns)[2]["boundary"], halves(turns)[2]["split"]) == (2, "read")
