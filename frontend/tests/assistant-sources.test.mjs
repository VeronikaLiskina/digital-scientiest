import assert from "node:assert/strict";
import test from "node:test";

import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";

import {
  AssistantSources,
  uniqueAssistantSources,
} from "../src/pages/reader/AssistantSources.ts";
import * as citationHelpers from "../src/pages/reader/AssistantSources.ts";

const firstSource = {
  source_id: "chunk-10",
  publication_id: 1,
  publication_title: "Первая публикация",
  chunk_id: 10,
  chunk_index: 2,
  similarity: 0.91,
};

test("does not render the sources block without used sources", () => {
  const html = renderToStaticMarkup(
    createElement(AssistantSources, { sources: [] }),
  );

  assert.equal(html, "");
});

test("renders a separate deduplicated sources block", () => {
  const duplicateSource = { ...firstSource };
  const secondSource = {
    ...firstSource,
    source_id: "chunk-20",
    publication_id: 2,
    publication_title: "Вторая публикация",
    chunk_id: 20,
    chunk_index: 4,
  };
  const sources = [firstSource, duplicateSource, secondSource];

  assert.deepEqual(
    uniqueAssistantSources(sources).map((source) => source.source_id),
    ["chunk-10", "chunk-20"],
  );

  const html = renderToStaticMarkup(
    createElement(AssistantSources, { sources }),
  );

  assert.match(html, /aria-label="Источники"/);
  assert.match(html, />Источники</);
  assert.equal(html.match(/Первая публикация/g)?.length, 1);
  assert.equal(html.match(/Вторая публикация/g)?.length, 1);
  assert.match(html, /href="\/publications\/1\?chunk=10"/);
});

test("keeps the original quote and PDF version available after reindexing", () => {
  const source = { ...firstSource, page_number: 7, source_file_id: 4,
    source_file_hash: "a".repeat(64), quote: "Exact preserved evidence <not markup>." };
  const html = renderToStaticMarkup(createElement(AssistantSources, { sources: [source] }));
  assert.match(html, /Exact preserved evidence &lt;not markup&gt;/);
  assert.match(html, /стр\. 7/);
  assert.match(html, /aaaaaaaaaaaa/);
  assert.match(html, /version=aaaaaaaa/);
});

test("legacy citations explicitly indicate missing saved evidence and page", () => {
  const html = renderToStaticMarkup(createElement(AssistantSources, { sources: [firstSource] }));
  assert.match(html, /Страница неизвестна/);
  assert.match(html, /Снимок цитаты не сохранён/);
  assert.doesNotMatch(html, /#page=/);
});

test("PDF page links use only a known positive integer page", () => {
  assert.equal(citationHelpers.pdfPageUrl("/api/source-files/4/download", 7), "/api/source-files/4/download#page=7");
  for (const page of [undefined, null, 0, -1, 1.5, NaN]) {
    assert.equal(citationHelpers.pdfPageUrl("/api/source-files/4/download", page), "/api/source-files/4/download");
  }
});

test("missing PDFs and changed versions cannot masquerade as original evidence", () => {
  const source = { ...firstSource, source_file_id: 4, source_file_hash: "original" };
  assert.equal(citationHelpers.citationAvailability(source, { pdf_available: false, file_hash: "original" }), "unavailable");
  assert.equal(citationHelpers.citationAvailability(source, { pdf_available: true, file_hash: "changed" }), "changed");
  assert.equal(citationHelpers.citationAvailability(source, { pdf_available: true, file_hash: "original" }), "available");
});

test("a removed chunk is reported as stale instead of highlighted", () => {
  assert.equal(citationHelpers.selectedCitationStatus(10, [], false, null, null), "missing");
  assert.equal(citationHelpers.selectedCitationStatus(10, [{ id: 10 }], false, "old", "new"), "changed");
  assert.equal(citationHelpers.selectedCitationStatus(10, [{ id: 10 }], false, "old", "old"), "current");
});
