'''Tests for the Rack, RackItem and RackPort models.'''
from django.contrib.auth.models import User
from django.core.exceptions import ValidationError
from django.test import TestCase

from .models import Homelab, LayoutError, Rack, RackItem, RackPort, Server, UserProfile


class RackFixtureMixin:
    '''Creates user alice with a homelab and a 12U rack.'''

    def setUp(self):
        self.user = User.objects.create_user('alice', password='pw')
        UserProfile.objects.create(user=self.user)
        self.homelab = Homelab.objects.create(name='Lab', user=self.user)
        self.rack = Rack.objects.create(name='Main', height_u=12, homelab=self.homelab,
                                        user=self.user)

    def item(self, **kwargs):
        '''Creates a device in the fixture rack.'''
        return RackItem.objects.create(rack=self.rack, **kwargs)

    def port(self, item, number):
        '''Returns port `number` of `item`.'''
        return item.ports.get(number=number)


class RackPlacementTests(RackFixtureMixin, TestCase):
    '''Placement rules: bounds, overlap and auto placement.'''

    def test_u_numbers_top_to_bottom(self):
        self.assertEqual(self.rack.u_numbers(), list(range(12, 0, -1)))

    def test_is_free_bounds_and_overlap(self):
        self.item(position_u=5, height_u=2)  # occupies U5-U6
        self.assertTrue(self.rack.is_free(1, 4))
        self.assertFalse(self.rack.is_free(4, 2))
        self.assertFalse(self.rack.is_free(12, 2))
        self.assertFalse(self.rack.is_free(0, 1))

    def test_is_free_excludes_self(self):
        it = self.item(position_u=5, height_u=2)
        self.assertTrue(self.rack.is_free(6, 2, exclude_item_id=it.id))

    def test_free_position_prefers_top(self):
        self.item(position_u=12)
        self.assertEqual(self.rack.free_position(2), 10)

    def test_free_position_none_when_full(self):
        self.item(position_u=1, height_u=12)
        self.assertIsNone(self.rack.free_position(1))

    def test_clean_rejects_overlap(self):
        self.item(position_u=5)
        with self.assertRaises(ValidationError):
            RackItem(rack=self.rack, position_u=5).full_clean()

    def test_clean_rejects_missing_position(self):
        with self.assertRaises(ValidationError) as ctx:
            RackItem(rack=self.rack, position_u=None).full_clean()
        self.assertIn('No free space in this rack for a 1U device.',
                      ctx.exception.message_dict['position_u'])

    def test_grid_row_start(self):
        # 12U rack, 2U device at U9 -> top U10 -> third row from the top
        self.assertEqual(self.item(position_u=9, height_u=2).grid_row_start, 3)


class RackLayoutTests(RackFixtureMixin, TestCase):
    '''Rack.apply_layout validates the whole layout and saves it atomically.'''

    def test_apply_layout_swap(self):
        a, b = self.item(position_u=5), self.item(position_u=6)
        self.rack.apply_layout({a.id: 6, b.id: 5})
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual((a.position_u, b.position_u), (6, 5))

    def test_apply_layout_overlap_atomic(self):
        a, b = self.item(position_u=5), self.item(position_u=8)
        with self.assertRaises(LayoutError):
            self.rack.apply_layout({a.id: 8})
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual((a.position_u, b.position_u), (5, 8))

    def test_apply_layout_partial_failure_saves_nothing(self):
        a, b = self.item(position_u=5), self.item(position_u=8)
        with self.assertRaises(LayoutError):
            self.rack.apply_layout({a.id: 1, b.id: 13})
        a.refresh_from_db()
        self.assertEqual(a.position_u, 5)

    def test_apply_layout_out_of_bounds(self):
        tall = self.item(position_u=1, height_u=2)
        with self.assertRaises(LayoutError):
            self.rack.apply_layout({tall.id: 12})

    def test_apply_layout_rejects_non_int(self):
        a = self.item(position_u=5)
        with self.assertRaises(LayoutError):
            self.rack.apply_layout({a.id: 'x'})

    def test_apply_layout_foreign_item(self):
        other = Rack.objects.create(name='Other', homelab=self.homelab, user=self.user)
        foreign = RackItem.objects.create(rack=other, position_u=1)
        with self.assertRaises(LayoutError):
            self.rack.apply_layout({foreign.id: 3})
        foreign.refresh_from_db()
        self.assertEqual(foreign.position_u, 1)


class RackItemDisplayTests(RackFixtureMixin, TestCase):
    '''Names, colors and port grid of devices.'''

    def test_display_fallbacks(self):
        server = Server.objects.create(name='pve-01', homelab=self.homelab, user=self.user)
        self.assertEqual(self.item(position_u=1, server=server).display_name(), 'pve-01')
        self.assertEqual(self.item(position_u=2, item_type='SWITCH').display_name(), 'Switch')
        self.assertEqual(self.item(position_u=3, item_type='PATCHFIELD').display_name(),
                         'Patch panel')
        self.assertEqual(self.item(position_u=4, item_type='SWITCH').display_color(), '#1976d2')
        self.assertEqual(self.item(position_u=5, color='#123456').display_color(), '#123456')

    def test_text_color_contrast(self):
        self.assertEqual(self.item(position_u=1, color='#ffff00').text_color(), '#000')
        self.assertEqual(self.item(position_u=2, color='#1976d2').text_color(), '#fff')

    def test_port_grid(self):
        self.assertEqual(self.item(position_u=1, port_count=24).port_columns, 24)
        wide = self.item(position_u=2, port_count=48)
        self.assertEqual((wide.port_rows, wide.port_columns), (2, 24))

    def test_deleted_server_leaves_dangling_item(self):
        server = Server.objects.create(name='pve-01', homelab=self.homelab, user=self.user)
        it = self.item(position_u=1, name='old box', server=server)
        server.delete()
        it.refresh_from_db()
        self.assertIsNone(it.server)
        self.assertEqual(it.display_name(), 'old box')


class RackPortTests(RackFixtureMixin, TestCase):
    '''Port syncing and symmetric port links.'''

    def setUp(self):
        super().setUp()
        self.patch = self.item(position_u=12, item_type='PATCHFIELD', port_count=4)
        self.switch = self.item(position_u=11, item_type='SWITCH', port_count=4)

    def link(self, port, target):
        '''Links `port` to `target` (or clears it with None) and saves.'''
        port.connected_port = target
        port.save()

    def assertLinked(self, a, b):  # pylint: disable=invalid-name
        '''Asserts that ports a and b point at each other and are connected.'''
        a.refresh_from_db()
        b.refresh_from_db()
        self.assertEqual((a.connected_port_id, b.connected_port_id), (b.id, a.id))
        self.assertEqual((a.status, b.status), ('CONNECTED', 'CONNECTED'))

    def assertUnlinked(self, p):  # pylint: disable=invalid-name
        '''Asserts that port p has no partner and is unconnected.'''
        p.refresh_from_db()
        self.assertIsNone(p.connected_port_id)
        self.assertEqual(p.status, 'UNCONNECTED')

    def test_sync_ports_grow_and_shrink(self):
        self.assertEqual(list(self.patch.ports.values_list('number', flat=True)), [1, 2, 3, 4])
        self.patch.port_count = 2
        self.patch.save()
        self.assertEqual(list(self.patch.ports.values_list('number', flat=True)), [1, 2])

    def test_link_is_symmetric(self):
        a, b = self.port(self.patch, 1), self.port(self.switch, 1)
        self.link(a, b)
        self.assertLinked(a, b)

    def test_relink_clears_old_partner(self):
        a, b, c = self.port(self.patch, 1), self.port(self.switch, 1), self.port(self.switch, 2)
        self.link(a, b)
        a.refresh_from_db()
        self.link(a, c)
        self.assertUnlinked(b)
        self.assertLinked(a, c)

    def test_linking_to_taken_port_frees_third(self):
        a, b, c = self.port(self.patch, 1), self.port(self.switch, 1), self.port(self.patch, 2)
        self.link(b, c)
        self.link(a, b)
        self.assertUnlinked(c)
        self.assertLinked(a, b)

    def test_clearing_link_clears_partner(self):
        a, b = self.port(self.patch, 1), self.port(self.switch, 1)
        self.link(a, b)
        a.refresh_from_db()
        a.status = 'UNCONNECTED'
        self.link(a, None)
        self.assertUnlinked(a)
        self.assertUnlinked(b)

    def test_partner_status_kept_on_resave(self):
        a, b = self.port(self.patch, 1), self.port(self.switch, 1)
        self.link(a, b)
        b.refresh_from_db()
        b.status = 'FAULTY'
        b.save()
        a.refresh_from_db()
        a.note = 'office desk'
        a.save()
        b.refresh_from_db()
        self.assertEqual((b.status, b.connected_port_id), ('FAULTY', a.id))

    def test_new_link_promotes_reserved_partner(self):
        a, b = self.port(self.patch, 1), self.port(self.switch, 1)
        b.status = 'RESERVED'
        b.save()
        self.link(a, b)
        self.assertLinked(a, b)

    def test_port_shrink_clears_partner_link(self):
        a, b = self.port(self.patch, 1), self.port(self.switch, 3)
        self.link(a, b)
        self.switch.port_count = 2
        self.switch.save()
        a.refresh_from_db()
        self.assertIsNone(a.connected_port_id)

    def test_tooltip_and_target_label(self):
        a, b = self.port(self.patch, 1), self.port(self.switch, 3)
        a.note = 'office desk'
        self.link(a, b)
        a.refresh_from_db()
        self.assertEqual(a.target_label(), 'Switch · Port 3')
        self.assertEqual(a.tooltip(), 'Port 1 · Connected → Switch · Port 3 · office desk')
        self.assertEqual(str(a), 'Main / Patch panel · Port 1')
