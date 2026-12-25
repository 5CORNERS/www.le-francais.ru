import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

// The verb page's dictionary script, tested here because this is the repository's only JS test setup.
const scriptDir = resolve(process.cwd(), '../conjugation/static/conjugation/js');
const article = {
  verb: 'parler',
  moderationStatus: 'approved',
  comment: null,
  groups: [{ romanNumeral: null, title: null, meanings: [{ description: 'говорить', examples: [] }] }],
  phrases: [],
  idioms: [],
};
const containers =
  '<div class="dictionnaire" data-verb="parler" data-api-base="https://coverbe.web.app/api/"></div>'.repeat(2);
const embed = (json) => `<script type="application/json" id="coverbe-article">${json}</script>`;

describe.each(['dictionary.js', 'dictionary.min.js'])('%s', (file) => {
  const run = async (html) => {
    document.body.innerHTML = html;
    window.eval(readFileSync(resolve(scriptDir, file), 'utf8'));
    await new Promise((done) => setTimeout(done, 0));
  };
  const titles = () => [...document.querySelectorAll('.dictionnaire h2')].map((h2) => h2.textContent);

  beforeEach(() => {
    vi.spyOn(console, 'log').mockImplementation(() => {});
    window.fetch = globalThis.fetch = vi.fn(async () => ({ status: 200, json: async () => article }));
  });
  afterEach(() => vi.restoreAllMocks());

  it('renders both containers without fetching', async () => {
    await run(embed(JSON.stringify(article)) + containers);
    expect(titles()).toEqual(['Перевод глагола PARLER', 'Перевод глагола PARLER']);
    expect(document.body.textContent).toContain('говорить');
    expect(fetch).not.toHaveBeenCalled();
  });

  it.each([
    ['absent', ''],
    ['invalid', embed('{')],
    ['not an object', embed('null')],
    ['for another verb', embed(JSON.stringify({ ...article, verb: 'finir' }))],
  ])('fetches when the embedded article is %s', async (_, html) => {
    await run(html + containers);
    expect(fetch).toHaveBeenCalledWith('https://coverbe.web.app/api/cGFybGVy', expect.anything());
    expect(titles()).toEqual(['Перевод глагола PARLER', 'Перевод глагола PARLER']);
  });
});
