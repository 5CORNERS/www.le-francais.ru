# -*- coding: utf-8 -*-
from __future__ import absolute_import, unicode_literals
from django.test import SimpleTestCase
from custom_user.exercise_proofreader import (
    proofread_text,
    build_inline_diff_html,
    fix_typography,
    fix_abbreviations_and_spacing,
    fix_grammar_and_punctuation
)


class ExerciseProofreaderTestCase(SimpleTestCase):

    def test_typography_quotes_and_dashes(self):
        text = 'Слово "voiture" - это машина.'
        sugg, reasons = proofread_text(text)
        self.assertEqual(sugg, 'Слово «voiture» — это машина.')
        tags = [r['tag'] for r in reasons]
        self.assertIn('кавычки', tags)
        self.assertIn('тире', tags)

    def test_html_tag_protection(self):
        text = '<span class="text-warning"><i><b>"mot"</b></i></span> - это пример.'
        sugg, reasons = proofread_text(text)
        # Attribute 'class="text-warning"' must NOT be broken into 'class=«text-warning»'!
        self.assertTrue('class="text-warning"' in sugg)
        self.assertTrue('«mot»' in sugg)
        self.assertTrue(' — ' in sugg)

    def test_abbreviations_spacing(self):
        text = 'Смотрите т.е. здесь, а также т.д. и т.п.'
        sugg, reasons = proofread_text(text)
        self.assertIn('т. е.', sugg)
        self.assertIn('т. д.', sugg)
        self.assertIn('т. п.', sugg)

    def test_expand_abbreviations(self):
        text = 'Существительное в женск. роде и муж. роде.'
        sugg, reasons = proofread_text(text)
        self.assertEqual(sugg, 'Существительное в женском роде и мужском роде.')

    def test_grammar_tak_zhe_and_kak_v_primere(self):
        text = 'Дополните фразу словами также как в примере.'
        sugg, reasons = proofread_text(text)
        self.assertEqual(sugg, 'Дополните фразу словами, так же, как в примере.')
        tags = [r['tag'] for r in reasons]
        self.assertIn('так же, как', tags)
        self.assertIn('запятая', tags)

    def test_numeral_affixes(self):
        text = 'В 1-ый раз и во 2-ой раз.'
        sugg, reasons = proofread_text(text)
        self.assertEqual(sugg, 'В 1-й раз и во 2-й раз.')

    def test_inline_diff_html(self):
        orig = 'Дополните также как в примере'
        sugg = 'Дополните, так же, как в примере'
        diff = build_inline_diff_html(orig, sugg)
        self.assertIn('<del class="diff-del">', diff)
        self.assertIn('<ins class="diff-ins">', diff)

    def test_dash_before_kak_v_primere_never_adds_comma(self):
        text = 'Напишите, в каком году они произошли — как в примере.'
        sugg, reasons = proofread_text(text)
        self.assertEqual(sugg, text)
        self.assertEqual(len(reasons), 0)

    def test_hyphen_before_kak_v_primere_converts_to_dash_without_comma(self):
        text = 'Напишите, в каком году они произошли - как в примере.'
        sugg, reasons = proofread_text(text)
        self.assertEqual(sugg, 'Напишите, в каком году они произошли — как в примере.')
        tags = [r['tag'] for r in reasons]
        self.assertEqual(tags, ['тире'])

    def test_capitalized_vy_preserved_after_punctuation(self):
        text = 'В некоторых — нет. Вы помните, что это исключение.'
        sugg, reasons = proofread_text(text)
        self.assertIn('Вы помните', sugg)
        self.assertNotIn('вы помните', sugg)

    def test_parenthesis_before_kak_v_primere(self):
        text = 'Дополните таблицу (невозвратный / возвратный) — как в примере.'
        sugg, reasons = proofread_text(text)
        self.assertEqual(sugg, text)

    def test_quotes_nested_inside_guillemets_preserved(self):
        # Straight quotes inside guillemets must stay straight quotes and NEVER become ««Я»»
        text = 'помните: фраза «"Я" бывают разными» имеет непосредственное отношение'
        sugg, reasons = proofread_text(text)
        self.assertEqual(sugg, text)
        self.assertNotIn('««', sugg)

        text2 = '«"Я"»'
        sugg2, reasons2 = proofread_text(text2)
        self.assertEqual(sugg2, text2)

    def test_missing_space_after_comma(self):
        text = 'Вы помните,что нужно заучивать'
        sugg, reasons = proofread_text(text)
        self.assertEqual(sugg, 'Вы помните, что нужно заучивать.')

    def test_abbreviation_spacing_and_affixes(self):
        text = 'во 2м лице мн.ч. и в 1-ом лице ед.числа'
        sugg, reasons = proofread_text(text)
        self.assertEqual(sugg, 'во 2-м лице мн. ч. и в 1-м лице ед. числа')

    def test_comma_before_kak_i(self):
        text = 'является исключением как и у других глаголов'
        sugg, reasons = proofread_text(text)
        self.assertEqual(sugg, 'является исключением, как и у других глаголов')

    def test_smileys_protected(self):
        self.assertEqual(proofread_text('другим :) Повторим?')[0], 'другим :) Повторим?')
        self.assertEqual(proofread_text('прописью ;)')[0], 'прописью ;)')
        self.assertEqual(proofread_text('бывает. :)')[0], 'бывает. :)')
        self.assertEqual(proofread_text('удачи :-)')[0], 'удачи :-)')
        self.assertEqual(proofread_text('отлично :D')[0], 'отлично :D')

    def test_grammar_abbreviations_expansion(self):
        # Awkward abbreviations like 'единств. числа' MUST be expanded
        self.assertIn('единственного числа', proofread_text('обращение к женщине единств. числа')[0])
        self.assertIn('единственного числа', proofread_text('в форме единст. числа')[0])
        self.assertIn('множественного числа', proofread_text('в форме множеств. числа')[0])

        # Valid standard abbreviations like 'ед. числа', 'мн. числа', 'ед. ч.', 'мн. ч.' MUST be preserved!
        self.assertEqual(proofread_text('мужского рода ед. числа')[0], 'мужского рода ед. числа')
        self.assertEqual(proofread_text('формы мужск. рода мн. числа')[0], 'формы мужск. рода мн. числа')
        self.assertIn('в ед. ч. и мн. ч.', proofread_text('в ед. ч. и мн. ч.')[0])

        # Other informals
        self.assertIn('во французском языке', proofread_text('во франц.яз. два глагола')[0])
        self.assertIn('1-го лица', proofread_text('от основы 1 лица мн. числа')[0])
        self.assertIn('3-м лице', proofread_text('глагол в 3 лице')[0])

    def test_repeating_conjunctions(self):
        self.assertIn('и одно, и другое', proofread_text('и одно и другое')[0])
        self.assertIn('и то, и другое', proofread_text('и то и другое')[0])
        self.assertIn('и про город, и про страну', proofread_text('и про город и про страну')[0])
        self.assertIn(', и глагол', proofread_text('и глагол rendre и глагол faire')[0])
        self.assertIn('как в прямом, так и в переносном значении', proofread_text('как в прямом так и в переносном значении')[0])

    def test_sentence_end_dot_and_trailing_colon(self):
        # Adding missing terminal period
        sugg, _ = proofread_text('Расположите формы глагола apercevoir в порядке я → ты → он → мы → вы → они', field='tasktext')
        self.assertTrue(sugg.endswith('они.'))
        self.assertIn('<span class="text-warning"><i><b>apercevoir</b></i></span>', sugg)

        # Replacing trailing colon
        sugg2, _ = proofread_text('Найдите 11 правильных глаголов, которые мы выучили на наших последних уроках:', field='tasktext')
        self.assertTrue(sugg2.endswith('уроках.'))
        self.assertNotIn('уроках:', sugg2)

        # Parentheses with terminal punctuation preserved without double dot
        sugg3, _ = proofread_text('(Je viens manger. — Я прихожу поесть.)', field='feedback')
        self.assertTrue(sugg3.endswith('поесть.)'))
        self.assertFalse(sugg3.endswith('поесть.).'))

        # Headings do NOT get periods
        sugg4, _ = proofread_text('le verbe apercevoir au Présent', field='titel')
        self.assertEqual(sugg4, 'le verbe apercevoir au Présent')

    def test_smart_typos_and_grammar_fixes(self):
        # 1. Spelling / typos
        self.assertEqual(proofread_text('пачаться на морозе')[0], 'пачкаться на морозе')
        self.assertEqual(proofread_text('глаголы, имееющие основу')[0], 'глаголы, имеющие основу')
        self.assertEqual(proofread_text('в в составных временах')[0], 'в составных временах')
        self.assertEqual(proofread_text('в не возвратной форме')[0], 'в невозвратной форме')
        self.assertEqual(proofread_text('глаголы исключения')[0], 'глаголы-исключения')
        self.assertEqual(proofread_text('парадигмы спряжение')[0], 'парадигмы спряжения')
        self.assertEqual(proofread_text('она может относится к')[0], 'она может относиться к')
        self.assertEqual(proofread_text('должен стоят глагол')[0], 'должен стоять глагол')

    def test_double_spaces_and_french_punctuation(self):
        self.assertEqual(proofread_text('Найдите 11  слов')[0], 'Найдите 11 слов.')
        self.assertEqual(proofread_text('в настоящее время !')[0], 'в настоящее время!')
        self.assertEqual(proofread_text('соответствует ?')[0], 'соответствует?')
        self.assertEqual(proofread_text('по общему правилу : следующее')[0], 'по общему правилу: следующее')
        self.assertEqual(proofread_text('(например manger)')[0], '(например, manger)')
        self.assertEqual(proofread_text('слова).Самый')[0], 'слова). Самый')

    def test_highlight_key_verbs_moderation(self):
        # Bare key verb after 'глагола'
        sugg, reasons = proofread_text('Повторяем формы глагола croire.')
        self.assertEqual(sugg, 'Повторяем формы глагола <span class="text-warning"><i><b>croire</b></i></span>.')
        tags = [r['tag'] for r in reasons]
        self.assertIn('выделение', tags)

        # Existing highlight should never be double-wrapped
        already_styled = 'У глагола <span class="text-warning"><i><b>s\'appeler</b></i></span> сложная орфография.'
        sugg2, reasons2 = proofread_text(already_styled)
        self.assertEqual(sugg2, already_styled)

        # Two verbs joined by 'и'
        sugg3, reasons3 = proofread_text('глагола se promener и s\'occuper.')
        self.assertIn('<span class="text-warning"><i><b>se promener</b></i></span>', sugg3)
        self.assertIn('<span class="text-warning"><i><b>s\'occuper</b></i></span>', sugg3)
