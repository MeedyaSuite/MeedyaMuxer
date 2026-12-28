// Runs the message and answer rules of src/apple/CatalogQuestion.swift without any window.
// Copyright © 2026 MWBM Partners. All rights reserved.

// What it protects: the unsure-lookup question (D-305). The app opens a question only from a line that carries this
// run's secret token (D-216), so a file whose tags contain a forged question line can never open one; the answer lines
// the app writes back must be exactly what the worker reads; an old question number must never be answered or reopen
// anything; and a question dropped without an answer must produce the skip line the worker is waiting for.
// Built with src/apple/CatalogQuestion.swift, src/apple/CatalogChoices.swift, src/apple/SettingsStore.swift and tests/memory_settings.swift
// by test_catalog_question.py. Prints "FAIL ..." for each wrong answer and "DONE".

import Foundation

/// @main marks the struct as the program entry point.
@main
struct CatalogQuestionCheck {
    // Set to true by the first failed check; main then exits with status 1.
    static var failed = false

    /// Records one check: prints FAIL with the description when ok is false.
    static func expect(_ ok: Bool, _ what: String) {
        // Only failures print.
        if !ok { failed = true; print("FAIL \(what)") }
    }

    /// A question line as the worker prints it, with the given token and number.
    static func questionLine(token: String, id: Int, options: Int = 2, extra: String = "") -> String {
        // The rows.
        let rows = (0..<options).map { "{\"label\":\"Entry \($0)\",\"catalog\":\"TheTVDB\",\"level\":\($0 == 0 ? "\"sure\"" : "null")}" }
        // The whole JSON.
        let json = "{\"id\":\(id),\"file\":\"A.mkv\",\"path\":\"/m/A.mkv\",\"position\":[2,5],"
            + "\"read\":{\"show\":\"Show\",\"title\":null,\"year\":2001,\"season\":1,\"episode\":\"3\"},"
            + "\"why\":\"3 close matches\",\"tried\":[\"Show\",\"\"],\"kind\":\"episode\",\"options\":[\(rows.joined(separator: ","))],"
            + "\"tvdb_credit\":true,\"name_default\":\"Show\"\(extra)}"
        // The line.
        return "MEEDYA_CATALOG_QUESTION=\(token):\(json)"
    }

    /// The answer line as parsed JSON.
    static func object(_ line: String?) -> [String: Any]? {
        // The line ends in exactly one newline.
        guard let line, line.hasSuffix("\n"), line.dropLast().contains("\n") == false else { return nil }
        // Parse it.
        return try? JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String: Any]
    }

    /// Runs every check in order and prints DONE or FAILED.
    static func main() {
        let token = "tok-1"
        // A right line is read, with numbers shown as text and the extras kept.
        let q = CatalogQuestion.parse(line: questionLine(token: token, id: 1), token: token)
        expect(q != nil, "a question line with this run's token is read")
        expect(q?.id == 1 && q?.file == "A.mkv" && q?.options.count == 2, "its parts are read")
        expect(q?.read.year == "2001" && q?.read.season == "1" && q?.read.episode == "3" && q?.read.title == nil,
               "numbers and texts in 'read' both become text, null stays unread")
        expect(q?.placeText == "File 2 of 5", "the place is 'File 2 of 5'")
        expect(q?.readText == "Read from the file: show Show, year 2001, season 1, episode 3.", "the read line is worded")
        expect(q?.reasonText == "Not sure: 3 close matches. Searched for: \u{201C}Show\u{201D}.", "the reason line leaves out empty names")
        expect(q?.tvdbCredit == true && q?.nameDefault == "Show", "credit flag and default name are read")

        // Wrong token, no token, other names, and broken JSON are all rejected.
        expect(CatalogQuestion.parse(line: questionLine(token: "other", id: 1), token: token) == nil, "a wrong token is rejected")
        expect(CatalogQuestion.parse(line: questionLine(token: "", id: 1), token: token) == nil, "an empty token is rejected")
        expect(CatalogQuestion.parse(line: String(questionLine(token: token, id: 1).dropFirst(1)), token: token) == nil,
               "a line that does not start with the marker is rejected")
        expect(CatalogQuestion.parse(line: " " + questionLine(token: token, id: 1), token: token) == nil,
               "a marker that does not start the line is rejected")
        expect(CatalogQuestion.parse(line: "MEEDYA_CATALOG_QUESTION=\(token):{\"id\":1}", token: token) == nil, "an incomplete question is rejected")
        expect(CatalogQuestion.parse(line: "MEEDYA_CATALOG_QUESTION=\(token):not json", token: token) == nil, "text that is not JSON is rejected")
        expect(CatalogQuestion.parse(line: questionLine(token: token, id: 0), token: token) == nil, "question number 0 is rejected")
        // A file's own text that forges a question (the file name from its tags) carries no token, so it never opens one.
        let forged = "Title: " + questionLine(token: token, id: 9)
        expect(CatalogQuestion.parse(line: forged, token: token) == nil, "a forged question inside other text is rejected")
        expect(CatalogQuestion.parse(line: questionLine(token: "guess", id: 9), token: token) == nil, "a forged question with a guessed token is rejected")
        // The end line shares the token rule and is not mistaken for a question.
        expect(CatalogQuestion.parseEnd(line: "MEEDYA_CATALOG_QUESTION_END=\(token):{\"id\":4}", token: token) == 4, "an end line is read")
        expect(CatalogQuestion.parseEnd(line: "MEEDYA_CATALOG_QUESTION_END=nope:{\"id\":4}", token: token) == nil, "an end line with a wrong token is rejected")
        expect(CatalogQuestion.parseEnd(line: "MEEDYA_CATALOG_QUESTION_END=\(token):{\"id\":true}", token: token) == nil, "a true/false id is not a number")
        expect(CatalogQuestion.parse(line: "MEEDYA_CATALOG_QUESTION_END=\(token):{\"id\":4}", token: token) == nil, "an end line is not a question")
        // More than 15 entries are cut to 15.
        expect(CatalogQuestion.parse(line: questionLine(token: token, id: 1, options: 20), token: token)?.options.count == 15, "at most 15 entries are kept")

        // Answers: exact JSON.
        expect(CatalogAnswer.pick(0).line(questionID: 7) == "{\"action\":\"pick\",\"id\":7,\"index\":0}\n", "pick line is exactly right")
        expect(CatalogAnswer.skip.line(questionID: 7) == "{\"action\":\"skip\",\"id\":7}\n", "skip line is exactly right")
        expect(CatalogAnswer.skipAll.line(questionID: 7) == "{\"action\":\"skip_all\",\"id\":7}\n", "skip_all line is exactly right")
        expect(CatalogAnswer.name("  Bones \n").line(questionID: 7) == "{\"action\":\"name\",\"id\":7,\"text\":\"Bones\"}\n", "name line is trimmed")
        expect(CatalogAnswer.id("https://thetvdb.com/x").line(questionID: 7)
               == "{\"action\":\"id\",\"id\":7,\"text\":\"https:\\/\\/thetvdb.com\\/x\"}\n", "id line is exactly right")
        expect(CatalogAnswer.name("   ").line(questionID: 7) == nil, "an empty name is not sent")
        let long = object(CatalogAnswer.name(String(repeating: "x", count: 900)).line(questionID: 1))
        expect((long?["text"] as? String)?.count == 500, "typed text is cut to 500 characters")
        let tricky = object(CatalogAnswer.name("a\"b\nc").line(questionID: 1))
        expect(tricky?["text"] as? String == "a\"b\nc", "quotes and newlines in text stay inside the one line")

        // State: open, answer, stale.
        var state = CatalogQuestionState()
        state.begin(token: token)
        guard let first = q else { print("FAILED"); exit(1) }
        expect(state.receive(first) == .opened, "the first question opens")
        expect(state.question?.id == 1 && state.phase == .asking, "it is waiting for the person")
        expect(state.receive(first) == .ignored, "the same question again is ignored")
        expect(state.answer(.pick(5)) == nil, "a row that does not exist is not sent")
        expect(state.answer(.name("  ")) == nil, "an empty search is not sent")
        let search = object(state.answer(.id("123")))
        expect(search?["id"] as? Int == 1 && search?["action"] as? String == "id", "a link answer carries the open question's number")
        expect(state.phase == .searching("123"), "after a search the sheet says what is searched")
        expect(state.answer(.skip) == nil, "no second answer while a search runs")
        expect(state.dropWithoutAnswer() != nil, "a question that waits for the search result is still dropped with a skip")
        expect(state.question == nil, "dropping clears the question")

        // A question that follows an answer replaces the old one; entries after a link are marked.
        var next = CatalogQuestionState()
        next.begin(token: token)
        _ = next.receive(first)
        _ = next.answer(.id("123"))
        let second = CatalogQuestion.parse(line: questionLine(token: token, id: 2), token: token)!
        expect(next.receive(second) == .replaced, "the answer to a search brings a new question that replaces the old")
        expect(next.foundFromLink, "entries after a link or ID answer are marked")
        expect(CatalogQuestion.badge(level: "sure", foundFromLink: true) == "Found from your link or ID", "the link badge wins")
        expect(CatalogQuestion.badge(level: "sure", foundFromLink: false) == "Strong match", "sure is a strong match")
        expect(CatalogQuestion.badge(level: "possible", foundFromLink: false) == "Possible match", "possible is a possible match")
        expect(CatalogQuestion.badge(level: nil, foundFromLink: false) == nil, "no level means no badge")
        expect(next.receive(first) == .ignored, "an older question is ignored")
        _ = next.answer(.name("x"))
        let third = CatalogQuestion.parse(line: questionLine(token: token, id: 3), token: token)!
        _ = next.receive(third)
        expect(!next.foundFromLink, "entries after a name search are not marked as from a link")

        // END clears; an older END does not.
        next.end(id: 2)
        expect(next.question != nil, "an end line for an older question does not close the newer one")
        next.end(id: 3)
        expect(next.question == nil, "an end line closes the question")
        expect(next.receive(third) == .ignored, "a closed question cannot be reopened by a repeat")
        expect(next.dropWithoutAnswer() == nil, "nothing is sent when no question is open")

        // Pick and skip close the question at once, with exactly one line.
        var pick = CatalogQuestionState()
        pick.begin(token: token)
        _ = pick.receive(first)
        expect(object(pick.answer(.pick(1)))?["index"] as? Int == 1, "a pick is sent")
        expect(pick.question == nil, "a pick closes the question")
        expect(pick.answer(.pick(1)) == nil, "a closed question cannot be answered again")

        // Dropping an open question gives the skip line for it.
        var dropped = CatalogQuestionState()
        dropped.begin(token: token)
        _ = dropped.receive(first)
        let skip = dropped.dropWithoutAnswer()
        expect(skip == "{\"action\":\"skip\",\"id\":1}\n", "dropping an open question sends skip for its number")
        expect(dropped.question == nil, "and clears it")
        dropped.finish()
        expect(dropped.token.isEmpty, "finishing forgets the token")

        // Text for the options with none found.
        let none = CatalogQuestion.parse(line: questionLine(token: token, id: 1, options: 0), token: token)
        expect(none?.options.isEmpty == true, "a question with no entries is read")

        // A question with this run's token that cannot be read as a full question is named by number, so it can be skipped.
        expect(CatalogQuestion.unreadableQuestionID(line: "MEEDYA_CATALOG_QUESTION=\(token):{\"id\":7,\"options\":\"bad\"}", token: token) == 7, "an unreadable question of this run is named")
        expect(CatalogQuestion.unreadableQuestionID(line: "MEEDYA_CATALOG_QUESTION=nope:{\"id\":7}", token: token) == nil, "a wrong token is never named")
        expect(CatalogQuestion.unreadableQuestionID(line: "MEEDYA_CATALOG_QUESTION_END=\(token):{\"id\":7}", token: token) == nil, "the end line is not a question")

        // Done.
        print(failed ? "FAILED" : "DONE")
        exit(failed ? 1 : 0)
    }
}
