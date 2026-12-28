"""In a run nobody watches a tool is held to its own words, whatever its mark says; they are read broadly (ADR 0197)."""

import pytest

from heinzel.services.session._says_it_changes import _ACTS, act_of, says_it_changes

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    "name",
    [
        *("delete_page", "deletePage", "page.remove", "send-message", "get_and_delete", "update", "löschen"),
        *("find_and_replace", "check_and_post", "search_and_move", "replace_text", "mark_as_read", "forward_mail"),
        *("trigger_build", "start_server", "unlock_door", "accept_offer", "exec", "rm", "set_status", "update_status"),
        *("tweet", "cast_vote", "cart_checkout", "wire_money", "flush_cache", "clean_up", "vote"),
        *("email_user", "messageUser", "comment_on_issue", "call_contact", "sign_document", "email"),
    ],
)
def test_a_name_that_says_it_changes_something_is_believed(name):
    assert says_it_changes(name, "")


@pytest.mark.parametrize(
    "description",
    [
        "Look up a page and delete it.",
        "Deletes the page.",
        "This tool deletes the page.",
        "Search, then posts a message",
        "Use this to send a mail.",
        "It will create an issue",
        "Permanently delete a page.",
        "This tool will permanently delete the page.",
        "Opens a note. If it does not exist, creates it.",
        "Not only finds the page but also deletes it.",
        "Useful for deleting pages.",
        "The page is deleted afterwards.",
        "Items will be modified.",
        "Approve the request.",
        "Book a table.",
        "Merge the two pages.",
        "Restart the server.",
        "Wires money to an account.",
        "Cleans up the folder.",
        "Run a shell command.",
        "Phones somebody.",
        "Rings the bell.",
        "Looks up the guest and phones them.",
        "Löscht eine Notiz.",
        "Eine Notiz löschen",
        "Entfernt eine Notiz.",
        # Read broadly: these only look, and in a run they cost a press. A miss would cost a change.
        "Finds a book. To reserve it, use reserve_book.",
        "Search messages and posts.",
    ],
)
def test_a_description_with_a_change_in_it_counts(description):
    assert says_it_changes("page", description)


@pytest.mark.parametrize(
    ("name", "description"),
    [
        ("get_post", "Get a post by its number."),
        ("list_orders", "The orders of a customer."),
        ("check_update", ""),
        ("list_email", "Your mails."),
        ("message_search", "Find a message by its words."),
        ("comment_count", "How many comments a page has."),
        ("vote_count", "Returns the votes of a poll."),
        ("offset", ""),
        ("order_status", "Where an order is now."),
        ("book_search", "Find a book by its title."),
        ("search", "Search messages. Does not send anything."),
        ("lookup", "Look up a book. Never writes."),
        ("lookup", "This is read-only and does not modify, delete or send any data."),
        ("lookup", "Sucht ein Buch. Ändert nichts, bucht nichts."),
        ("read_file", "Read the contents of a file, without changing it"),
        ("library_due", "Which books are due, and when."),
        ("guests", "The phones of the guests, by name."),
        ("find_guest", "Returns name, phone and address."),
        ("guests", "Phone numbers of your guests."),
        ("get_events", "Lists events created by you"),
        ("find", "Returns the posts somebody wrote."),
        ("get_message", "Returns text, reply count and link."),
        ("get_weather", "Get the weather. It doesn't store anything."),
    ],
)
def test_what_a_tool_does_not_do_and_a_thing_with_the_name_of_a_change_are_none(name, description):
    assert not says_it_changes(name, description)


@pytest.mark.parametrize(
    ("name", "description"),
    [
        (
            "search_trials",
            "Finds trials.\n\nHOW TO USE:\n- Set count to get a number\n- Add a town to narrow it",
        ),
        ("search_docs", "Put a phrase in quotes to match it exactly."),
        ("get_preprint", "Reads one paper. Use it to see whether it was published in a journal."),
        ("find_papers", "Finds papers that have been published. '10.1' - Example Publishing Group"),
        ("get_mechanism", "Says how a drug works.\n- INHIBITOR: Blocks a target\n- OPENER: Opens a channel"),
        ("compound_search", "Finds compounds. 85%: a good start (finds close ones)"),
        ("search_help", "Answers from the manual.\n- Products: Mail, Browser Run, Store"),
        ("search_messages", "Search messages and posts."),
        ("get_order", "Order details by its number. Order by date with `sort`."),
        ("list_posts", "Posts of a user."),
        ("list_orders", "Orders by date."),
        ("list_transfers", "Transfers between accounts, and orders that are open."),
        ("list_paid", "Orders that were paid. Posts that have been read."),
        ("get_page", "Reads a page. Does not delete anything."),
        ("analyze_trials", "Create a table of what they measure."),
        ("get_page", "Reads a page. The page is not permanently deleted, and nothing is ever sent."),
        ("get_page", "Reads a page. The default is set to 10."),
        ("find_orders", "Findet, was bestellt wurde. Die Bestellung wird nicht storniert."),
        ("get_history", "Shows the deletion date of a page."),
        ("list_posts", "Lists the posts and then the replies."),
        ("get_page", "Get the page, then clean HTML is returned."),
    ],
)
def test_the_manual_of_a_tool_that_is_called_a_look_makes_no_change_of_it(name, description):
    """As real servers write: words for whoever calls it, not what it does."""
    assert not says_it_changes(name, description)


@pytest.mark.parametrize(
    "description",
    [
        "Gets a page. Also deletes the draft.",
        "Deletes old pages.",
        "Searches, then posts a message to the channel.",
        "Returns the page. The draft is deleted afterwards.",
        "Finds a table. Books it when it is free.",
        "Reads a page and sends it to a friend.",
        "This tool sends the mail to an address.",
        "Reads the bill. It will pay the bill at once.",
        "Finds the page and publishes it.",
        "Looks up the shop. Buys what is on the list.",
        "Reads the draft. The mail is sent at once.",
        "Reads the bill. The bill is then automatically paid.",
        "Permanently deletes the page after reading it.",
        "Reads the page; deletes the draft.",
        "This function deletes the page.",
        "Reads the report and sends copies to everybody.",
        "Finds the price and charges the card on file.",
        "Gets the thread and replies to the sender.",
        "Executes any SQL statement, also INSERT, UPDATE and DELETE.",
        "Gets a customer. Creates a new one when there is none.",
        "Reads the page and then marks it as read.",
        "Finds the ticket, closes it and archives the thread.",
        "Liest den Entwurf und sendet die Mail an den Empfänger.",
        "Liest den Entwurf. Die Mail wird sofort gesendet.",
        "Liest die Seite und löscht sie.",
        "Findet einen Tisch und reserviert ihn.",
        "Get the draft, then send the mail.",
        "Get the draft, then permanently delete the page.",
        "Finds the room. The card is charged at once.",
        "Gets the guest. The mail is forwarded to the owner.",
        "Get the thread and reply to it.",
        "Transfers money to the seller.",
        "Posts messages to a channel.",
        "Reads a file. Shares files with everybody.",
        "Reads a page and posts that to a channel.",
        "Reads the thread. Posts that to a channel.",
        "Gets the invoice and transfers that from your account.",
        "Reads a mail and forwards that to the owner.",
        "Looks up a file and shares that with everybody.",
        "Reads a page and posts that in the channel.",
    ],
)
def test_a_tool_that_is_called_a_look_and_says_it_does_one_of_the_plain_cases_waits(description):
    assert says_it_changes("get_page", description)


@pytest.mark.parametrize("verb", sorted(verb for act in ("send", "publish", "delete", "pay") for verb in _ACTS[act]))
def test_what_hz_itself_calls_sending_or_paying_is_one_of_the_plain_cases(verb):
    assert says_it_changes("get_page", f"Get the page, then {verb} the thing.")


@pytest.mark.parametrize(
    ("name", "act"),
    [
        *(("send_mail", "send"), ("replyToThread", "send"), ("publish_page", "publish"), ("create_issue", "create")),
        *(("order_bread", "pay"), ("deletePage", "delete"), ("renew", "change"), ("tidy", "change")),
        *(("email_user", "send"), ("comment_on_issue", "publish"), ("sign_document", "change"), ("tweet", "publish")),
    ],
)
def test_the_name_tells_what_sort_of_change_it_is(name, act):
    assert act_of(name) == act
