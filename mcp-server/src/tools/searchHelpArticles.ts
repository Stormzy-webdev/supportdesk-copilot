import { z } from "zod";
import { ToolError } from "../errors.js";
import type { ToolDefinition } from "./types.js";

const MAX_RESULTS = 5;
const MAX_TERMS = 20;

const inputSchema = z.object({
  query: z
    .string()
    .trim()
    .min(2, "query must be at least 2 characters")
    .max(500, "query must be at most 500 characters")
    .describe("Keywords or a short description of the problem, e.g. 'timetable sync SYNC-401'"),
});

export interface ArticleResult {
  id: number;
  title: string;
  product_area: string;
  updated_at: string;
  body: string;
}

/**
 * Turn free text into a Postgres tsquery string that matches ANY of the words.
 *
 * Why not websearch_to_tsquery? It ANDs every word, so a natural question like
 * "teacher locked out after password attempts" finds nothing unless one article
 * contains every word. OR-ing the words and ranking by relevance works much
 * better for this kind of search.
 *
 * Only [a-z0-9] survive, so user input can never inject tsquery operators.
 */
export function toOrTsQuery(text: string): string {
  const words = text.toLowerCase().match(/[a-z0-9]+/g) ?? [];
  const unique = [...new Set(words.filter((w) => w.length > 1))].slice(0, MAX_TERMS);
  return unique.join(" | ");
}

export const searchHelpArticles = {
  name: "search_help_articles",
  title: "Search help articles",
  description:
    "Full-text search over Brightpath Learning's help centre articles. " +
    `Returns up to ${MAX_RESULTS} articles ranked by relevance, each with its numeric id, title, ` +
    "product_area, updated_at and full body text. Use the article id when citing a source. " +
    "If no results come back, try different keywords (e.g. an error code or product area).",
  inputSchema,
  async run(db, { query }) {
    const tsQuery = toOrTsQuery(query);
    if (!tsQuery) {
      throw new ToolError("query must contain at least one word of 2 or more letters or digits.");
    }

    // Ranking, in order:
    //   1. articles containing ALL the words (plainto_tsquery ANDs them), so an
    //      exact error code like "SYNC-401" beats an article that just says "sync" a lot;
    //   2. then relevance of the ANY-word match (ts_rank_cd);
    //   3. then id, so ties are stable.
    // plainto_tsquery treats its input as plain text, so raw user input is safe there.
    const { rows } = await db.query<ArticleResult>(
      `SELECT id,
              title,
              product_area,
              to_char(updated_at, 'YYYY-MM-DD') AS updated_at,
              body
         FROM help_articles,
              to_tsquery('english', $1) AS any_word,
              plainto_tsquery('english', $2) AS all_words
        WHERE search_vector @@ any_word
        ORDER BY (search_vector @@ all_words) DESC,
                 ts_rank_cd(search_vector, any_word) DESC,
                 id
        LIMIT $3`,
      [tsQuery, query, MAX_RESULTS],
    );

    return { query, result_count: rows.length, results: rows };
  },
} satisfies ToolDefinition<typeof inputSchema>;
