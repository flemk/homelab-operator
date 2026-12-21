'''Tests for the rack views.'''
import json

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from .forms import UserProfileForm
from .models import Homelab, Rack, RackItem, Server, UserProfile, Wiki
from .test_rack_models import RackFixtureMixin


class RackViewTestCase(RackFixtureMixin, TestCase):
    '''Logs in alice and provides a second user bob.'''

    def setUp(self):
        super().setUp()
        self.client.login(username='alice', password='pw')
        self.bob = User.objects.create_user('bob', password='pw')
        UserProfile.objects.create(user=self.bob)

    def as_bob(self):
        '''Switches the test client to bob.'''
        self.client.logout()
        self.client.login(username='bob', password='pw')


class SaveRackLayoutTests(RackViewTestCase):
    '''POST /rack/<id>/layout/'''

    def post_layout(self, body):
        '''Posts a raw body to the layout endpoint of the fixture rack.'''
        return self.client.post(reverse('save_rack_layout', args=[self.rack.id]),
                                body, content_type='application/json')

    def test_layout_post_saves(self):
        a, b = self.item(position_u=5), self.item(position_u=6)
        response = self.post_layout(json.dumps({'items': [
            {'id': a.id, 'position_u': 6}, {'id': b.id, 'position_u': 5}]}))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'ok': True})
        a.refresh_from_db()
        self.assertEqual(a.position_u, 6)

    def test_layout_post_rejects_garbage(self):
        a = self.item(position_u=5)
        for body in ['nope', json.dumps({'items': 'x'}),
                     json.dumps({'items': [{'id': a.id, 'position_u': 'x'}]}),
                     json.dumps({'items': [{'id': a.id}]})]:
            response = self.post_layout(body)
            self.assertEqual(response.status_code, 400, body)
            self.assertFalse(response.json()['ok'])
            self.assertTrue(response.json()['error'])
        a.refresh_from_db()
        self.assertEqual(a.position_u, 5)

    def test_layout_post_overlap_400(self):
        a, b = self.item(position_u=5), self.item(position_u=8)
        response = self.post_layout(json.dumps({'items': [{'id': a.id, 'position_u': 8}]}))
        self.assertEqual(response.status_code, 400)
        b.refresh_from_db()
        self.assertEqual(b.position_u, 8)

    def test_layout_post_other_user_404(self):
        a = self.item(position_u=5)
        self.as_bob()
        response = self.post_layout(json.dumps({'items': [{'id': a.id, 'position_u': 1}]}))
        self.assertEqual(response.status_code, 404)
        a.refresh_from_db()
        self.assertEqual(a.position_u, 5)

    def test_layout_get_405(self):
        response = self.client.get(reverse('save_rack_layout', args=[self.rack.id]))
        self.assertEqual(response.status_code, 405)


ITEM_POST = {'item_type': 'SWITCH', 'name': '', 'server': '', 'color': '#607d8b',
             'height_u': '1', 'position_u': '', 'port_count': '0', 'note': ''}


class RackCrudTests(RackViewTestCase):
    '''Create / edit / delete pages for racks.'''

    def test_create_rack(self):
        response = self.client.post(reverse('create_rack', args=[self.homelab.id]),
                                    {'name': 'R2', 'height_u': '24', 'note': ''})
        rack = Rack.objects.get(name='R2')
        self.assertRedirects(response, reverse('rack_layout', args=[rack.id]),
                             fetch_redirect_response=False)
        self.assertEqual((rack.homelab, rack.user, rack.height_u), (self.homelab, self.user, 24))

    def test_rack_shrink_blocked(self):
        self.item(position_u=10)
        response = self.client.post(reverse('edit_rack', args=[self.rack.id]),
                                    {'name': 'Main', 'height_u': '8', 'note': ''})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Devices occupy up to U10')
        self.rack.refresh_from_db()
        self.assertEqual(self.rack.height_u, 12)

    def test_delete_rack(self):
        response = self.client.get(reverse('delete_rack', args=[self.rack.id]))
        self.assertRedirects(response, reverse('dashboard', args=[self.homelab.id]),
                             fetch_redirect_response=False)
        self.assertFalse(Rack.objects.filter(id=self.rack.id).exists())


class RackItemCrudTests(RackViewTestCase):
    '''Create / edit / delete pages for devices.'''

    def test_create_item_autoplaces_top(self):
        response = self.client.post(reverse('create_rack_item', args=[self.rack.id]), ITEM_POST)
        self.assertRedirects(response, reverse('rack_layout', args=[self.rack.id]),
                             fetch_redirect_response=False)
        item = RackItem.objects.get(rack=self.rack)
        self.assertEqual((item.position_u, item.port_count, item.color), (12, 24, ''))
        self.assertEqual(item.ports.count(), 24)

    def test_create_item_keeps_chosen_color_and_ports(self):
        self.client.post(reverse('create_rack_item', args=[self.rack.id]),
                         {**ITEM_POST, 'color': '#ff0000', 'port_count': '8'})
        item = RackItem.objects.get(rack=self.rack)
        self.assertEqual((item.color, item.port_count), ('#ff0000', 8))

    def test_create_item_full_rack_error(self):
        self.item(position_u=1, height_u=12)
        response = self.client.post(reverse('create_rack_item', args=[self.rack.id]), ITEM_POST)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'No free space in this rack for a 1U device.')

    def test_create_item_overlap_error(self):
        self.item(position_u=4)
        response = self.client.post(reverse('create_rack_item', args=[self.rack.id]),
                                    {**ITEM_POST, 'position_u': '4'})
        self.assertContains(response, 'overlaps another device')

    def test_create_item_position_param(self):
        response = self.client.get(reverse('create_rack_item', args=[self.rack.id]) +
                                   '?position=4')
        self.assertEqual(response.context['form']['position_u'].value(), 4)

    def test_item_server_choices_scoped(self):
        mine = Server.objects.create(name='mine', homelab=self.homelab, user=self.user)
        other_lab = Homelab.objects.create(name='Other', user=self.user)
        theirs = Server.objects.create(name='theirs', homelab=other_lab, user=self.user)
        response = self.client.get(reverse('create_rack_item', args=[self.rack.id]))
        queryset = response.context['form'].fields['server'].queryset
        self.assertIn(mine, queryset)
        self.assertNotIn(theirs, queryset)

    def test_edit_and_delete_item(self):
        item = self.item(position_u=3, name='nas')
        response = self.client.post(reverse('edit_rack_item', args=[item.id]),
                                    {**ITEM_POST, 'item_type': 'SERVER', 'name': 'nas2',
                                     'position_u': '3'})
        self.assertRedirects(response, reverse('rack_layout', args=[self.rack.id]),
                             fetch_redirect_response=False)
        item.refresh_from_db()
        self.assertEqual((item.name, item.position_u), ('nas2', 3))
        self.client.get(reverse('delete_rack_item', args=[item.id]))
        self.assertFalse(RackItem.objects.filter(id=item.id).exists())


class RackPortFormTests(RackViewTestCase):
    '''Edit page of a port.'''

    def setUp(self):
        super().setUp()
        self.patch = self.item(position_u=12, item_type='PATCHFIELD', port_count=4)
        self.switch = self.item(position_u=11, item_type='SWITCH', port_count=4)
        self.a, self.b = self.port(self.patch, 1), self.port(self.switch, 1)

    def post_port(self, port, **data):
        '''Posts the port form with defaults for every field.'''
        body = {'status': port.status, 'connected_port': '', 'connected_item': '',
                'connected_server': '', 'note': ''}
        body.update(data)
        return self.client.post(reverse('edit_rack_port', args=[port.id]), body)

    def test_port_form_sets_connected(self):
        response = self.post_port(self.a, connected_port=self.b.id)
        self.assertRedirects(response, reverse('rack_layout', args=[self.rack.id]),
                             fetch_redirect_response=False)
        self.a.refresh_from_db()
        self.b.refresh_from_db()
        self.assertEqual((self.a.status, self.b.connected_port_id), ('CONNECTED', self.a.id))

    def test_port_form_unconnect_clears(self):
        self.a.connected_port = self.b
        self.a.save()
        self.a.refresh_from_db()
        self.post_port(self.a, status='UNCONNECTED', connected_port=self.b.id)
        self.a.refresh_from_db()
        self.b.refresh_from_db()
        self.assertIsNone(self.a.connected_port_id)
        self.assertIsNone(self.b.connected_port_id)
        self.assertEqual(self.a.status, 'UNCONNECTED')

    def test_port_form_marks_linked_port_faulty(self):
        self.a.connected_port = self.b
        self.a.save()
        self.a.refresh_from_db()
        self.post_port(self.a, status='FAULTY', connected_port=self.b.id)
        self.a.refresh_from_db()
        self.assertEqual((self.a.status, self.a.connected_port_id), ('FAULTY', self.b.id))

    def test_port_form_note_edit_keeps_faulty(self):
        self.a.connected_port = self.b
        self.a.save()
        self.a.status = 'FAULTY'
        self.a.save()
        self.a.refresh_from_db()
        self.post_port(self.a, connected_port=self.b.id, note='loose plug')
        self.a.refresh_from_db()
        self.assertEqual((self.a.status, self.a.note), ('FAULTY', 'loose plug'))

    def test_port_form_two_targets_error(self):
        response = self.post_port(self.a, connected_port=self.b.id, connected_item=self.switch.id)
        self.assertContains(response, 'Choose at most one connection target.')

    def test_port_form_note_only(self):
        self.post_port(self.a, status='RESERVED', note='printer')
        self.a.refresh_from_db()
        self.assertEqual((self.a.status, self.a.note), ('RESERVED', 'printer'))

    def test_port_choices_exclude_self(self):
        response = self.client.get(reverse('edit_rack_port', args=[self.a.id]))
        fields = response.context['form'].fields
        self.assertNotIn(self.a, fields['connected_port'].queryset)
        self.assertNotIn(self.patch, fields['connected_item'].queryset)
        self.assertIn(self.switch, fields['connected_item'].queryset)


class RackOwnershipTests(RackViewTestCase):
    '''Every rack page is private to the homelab owner.'''

    def test_other_user_gets_404(self):
        item = self.item(position_u=1, port_count=1)
        port = item.ports.first()
        self.as_bob()
        urls = [reverse('create_rack', args=[self.homelab.id]),
                reverse('edit_rack', args=[self.rack.id]),
                reverse('delete_rack', args=[self.rack.id]),
                reverse('create_rack_item', args=[self.rack.id]),
                reverse('edit_rack_item', args=[item.id]),
                reverse('delete_rack_item', args=[item.id]),
                reverse('edit_rack_port', args=[port.id])]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 404, url)
        self.assertTrue(RackItem.objects.filter(id=item.id).exists())


class ProfileToggleTests(RackViewTestCase):
    '''The profile page offers the rack toggle.'''

    def test_profile_has_show_rack(self):
        # Rendered via the form: /edit/profile/ itself crashes on Django 6 (format_html, pre-existing).
        form = UserProfileForm(instance=self.user.profile, user=self.user)
        self.assertIn('Show or hide the rack section in the UI', str(form['show_rack']))


class DashboardRackSectionTests(RackViewTestCase):
    '''The rack section on the dashboard.'''

    def dashboard(self):
        '''Returns the dashboard HTML of the fixture homelab.'''
        response = self.client.get(reverse('dashboard', args=[self.homelab.id]))
        self.assertEqual(response.status_code, 200)
        return response.content.decode()

    def test_dashboard_order(self):
        wiki = Wiki.objects.create(title='Welcome to Lab!', homelab=self.homelab)
        html = self.dashboard()
        positions = [html.index(wiki.title), html.index('id="rack-section"'),
                     html.index('ByteBuddies'), html.index('Ingresses')]
        self.assertEqual(positions, sorted(positions))

    def test_dashboard_draws_items(self):
        self.item(position_u=12, item_type='SWITCH', name='core-sw', port_count=8)
        html = self.dashboard()
        self.assertIn('core-sw', html)
        self.assertEqual(html.count('class="rack-port '), 8)
        self.assertIn('grid-row: 1 / span 1', html)
        self.assertNotIn('rack-add', html)  # read-only drawing

    def test_dashboard_linked_server_dot(self):
        server = Server.objects.create(name='pve-01', homelab=self.homelab, user=self.user)
        self.item(position_u=5, server=server)
        self.assertIn(f'id="server_{server.id}"', self.dashboard())

    def test_dashboard_empty_state(self):
        self.rack.delete()
        self.assertIn('No racks were found.', self.dashboard())

    def test_dashboard_hides_rack_when_toggled_off(self):
        self.user.profile.show_rack = False
        self.user.profile.save()
        self.assertNotIn('rack-section', self.dashboard())


class RackLayoutPageTests(RackViewTestCase):
    '''The layout editor page /rack/<id>/.'''

    def test_rack_layout_page(self):
        self.item(position_u=3, name='nas', port_count=2)
        response = self.client.get(reverse('rack_layout', args=[self.rack.id]))
        self.assertEqual(response.status_code, 200)
        for needle in ['rack_editor.js', 'rack-add', 'data-item-id', 'rack-up', 'rack-error',
                       reverse('save_rack_layout', args=[self.rack.id]), 'csrfmiddlewaretoken']:
            self.assertContains(response, needle)

    def test_rack_layout_other_user_404(self):
        self.as_bob()
        response = self.client.get(reverse('rack_layout', args=[self.rack.id]))
        self.assertEqual(response.status_code, 404)
