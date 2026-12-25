import unittest

from domain.events import PunishmentType
from domain.parser import parse_moderation_line


class ParserTests(unittest.TestCase):
    def test_mute_with_tag(self):
        line = (
            '[12:34:56] 㰳 ADMIN Helper MyNick [Staff] замутил игрока BadGuy ┃ tag123 '
            'по причине: флуд в чате'
        )
        event = parse_moderation_line(line, 'MyNick')
        self.assertIsNotNone(event)
        self.assertEqual(event.event_type, PunishmentType.MUTE)
        self.assertTrue(event.needs_screenshot)
        self.assertIn('<code>MyNick</code>', event.moderator_html)
        self.assertIn('<code>tag123</code>', event.target_html)
        self.assertEqual(event.reason, 'флуд в чате')

    def test_real_mute_line(self):
        line = (
            '[00:37:17] [Client thread/INFO] [CHAT] 㰳 H ┃ NaGiNaT замутил игрока '
            'GOD ┃ Tawerka_ на 5 часов по причине: 2.7'
        )
        event = parse_moderation_line(line, 'NaGiNaT')
        self.assertIsNotNone(event)
        self.assertEqual(event.event_type, PunishmentType.MUTE)
        self.assertEqual(event.reason, '2.7')
        self.assertIn('<code>Tawerka_</code>', event.target_html)

    def test_real_warn_line(self):
        line = (
            '[22:08:56] [Client thread/INFO] [CHAT] H ┃ TIMA_8_999 предупредил игрока '
            'V+ ┃ Timur20098 по причине: не флуди'
        )
        event = parse_moderation_line(line, 'TIMA_8_999')
        self.assertIsNotNone(event)
        self.assertEqual(event.event_type, PunishmentType.WARN)
        self.assertEqual(event.reason, 'не флуди')

    def test_warn_reason_label_without_tag(self):
        line = (
            '[03:35:12] [Client thread/INFO] [CHAT] H ┃ NaGiNaT предупредил игрока '
            'Just_Dead. Причина: Не флуди!'
        )
        event = parse_moderation_line(line, 'NaGiNaT')
        self.assertIsNotNone(event)
        self.assertEqual(event.event_type, PunishmentType.WARN)
        self.assertEqual(event.target_html, '<code>Just_Dead</code>')
        self.assertEqual(event.reason, 'Не флуди!')

    def test_warn_reason_label_with_tag(self):
        line = (
            '[00:27:45] [Client thread/INFO] [CHAT] H ┃ NaGiNaT предупредил игрока '
            'G ┃ VViar2. Причина: Не капси!'
        )
        event = parse_moderation_line(line, 'NaGiNaT')
        self.assertIsNotNone(event)
        self.assertEqual(event.event_type, PunishmentType.WARN)
        self.assertIn('<code>VViar2</code>', event.target_html)
        self.assertEqual(event.reason, 'Не капси!')

    def test_real_kick_line(self):
        line = (
            '[22:03:37] [Client thread/INFO] [CHAT] 㰳 M ┃ qwizzmi  кикнул игрока '
            'baggdar по причине: смени скин'
        )
        event = parse_moderation_line(line, 'qwizzmi')
        self.assertIsNotNone(event)
        self.assertEqual(event.event_type, PunishmentType.KICK)
        self.assertEqual(event.reason, 'смени скин')

    def test_missing_nickname_skips_real_mute(self):
        line = (
            '[00:37:17] [Client thread/INFO] [CHAT] 㰳 H ┃ NaGiNaT замутил игрока '
            'GOD ┃ Tawerka_ на 5 часов по причине: 2.7'
        )
        self.assertIsNone(parse_moderation_line(line, None))
        self.assertIsNone(parse_moderation_line(line, ''))

    def test_warn_without_tag(self):
        line = (
            '[01:02:03] MOD Helper MyNick предупредил игрока PlayerOne '
            'по причине: токсик.'
        )
        event = parse_moderation_line(line, 'MyNick')
        self.assertIsNotNone(event)
        self.assertEqual(event.event_type, PunishmentType.WARN)
        self.assertEqual(event.target_html, '<code>PlayerOne</code>')
        self.assertEqual(event.reason, 'токсик.')

    def test_kick(self):
        line = (
            '[23:59:01] 㰳 ADMIN Helper MyNick кикнул игрока Cheater ┃ xyz '
            'по причине: читы'
        )
        event = parse_moderation_line(line, 'MyNick')
        self.assertIsNotNone(event)
        self.assertEqual(event.event_type, PunishmentType.KICK)
        self.assertFalse(event.needs_screenshot)
        self.assertIsNotNone(event.dating)
        self.assertIsNotNone(event.timing)

    def test_other_moderator_ignored(self):
        line = (
            '[12:00:00] 㰳 ADMIN Helper OtherNick замутил игрока BadGuy '
            'по причине: тест'
        )
        self.assertIsNone(parse_moderation_line(line, 'MyNick'))

    def test_empty_inputs(self):
        self.assertIsNone(parse_moderation_line('', 'MyNick'))
        self.assertIsNone(parse_moderation_line('something', ''))


if __name__ == '__main__':
    unittest.main()
