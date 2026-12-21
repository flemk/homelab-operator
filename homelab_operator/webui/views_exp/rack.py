'''Views for racks, rack devices and their ports.'''
import json
import os

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from ..forms import RackForm, RackItemForm, RackPortForm
from ..models import Homelab, LayoutError, Rack, RackItem, RackPort


def _form_page(request, form, title, delete=None):
    '''Renders the generic form page; delete is (url, title, message) or None.'''
    context = {'form': form, 'form_title': title}
    if delete:
        context.update({
            'show_delete_option': True,
            'delete_url_confirmed': delete[0],
            'delete_url_declined': request.path,
            'delete_title': delete[1],
            'delete_message': delete[2],
        })
    return render(request, 'html_components/form.html', context)


@login_required
def rack_layout(request, rack_id):
    '''Layout editor of a rack: drag & drop devices, add devices, edit ports.'''
    rack = get_object_or_404(
        Rack.objects.prefetch_related(
            'items__server', 'items__ports__connected_port__item__server',
            'items__ports__connected_item__server', 'items__ports__connected_server'),
        id=rack_id, homelab__user=request.user)
    context = {
        'rack': rack,
        'homelab': rack.homelab,
        'api_key': os.environ.get('API_KEY', 'DEFAULT_API_KEY'),
    }
    return render(request, 'html/rack.html', context)


@login_required
def create_rack(request, homelab_id):
    '''Creates a rack in a homelab.'''
    homelab = get_object_or_404(Homelab, id=homelab_id, user=request.user)
    form = RackForm(request.POST or None)
    if request.method == 'POST' and form.is_valid():
        rack = form.save(commit=False)
        rack.homelab = homelab
        rack.user = request.user
        rack.save()
        messages.success(request, f'Rack {rack.name} created successfully')
        return redirect('rack_layout', rack_id=rack.id)
    return _form_page(request, form, 'Create Rack')


@login_required
def edit_rack(request, rack_id):
    '''Edits name, size and note of a rack.'''
    rack = get_object_or_404(Rack, id=rack_id, homelab__user=request.user)
    form = RackForm(request.POST or None, instance=rack)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, f'Rack {rack.name} updated successfully')
        return redirect('rack_layout', rack_id=rack.id)
    return _form_page(request, form, 'Edit Rack', delete=(
        f'/delete/rack/{rack.id}/', 'Delete Rack',
        f'You are about to delete Rack {rack.name} and all its devices. Do you want to proceed?'))


@login_required
def delete_rack(request, rack_id):
    '''Deletes a rack with all its devices.'''
    rack = get_object_or_404(Rack, id=rack_id, homelab__user=request.user)
    homelab_id = rack.homelab_id
    rack.delete()
    messages.success(request, f'Rack {rack.name} deleted successfully')
    return redirect('dashboard', homelab_id=homelab_id)


@login_required
def create_rack_item(request, rack_id):
    '''Adds a device to a rack; ?position=N preselects the slot.'''
    rack = get_object_or_404(Rack, id=rack_id, homelab__user=request.user)
    initial = {}
    if request.GET.get('position', '').isdigit():
        initial['position_u'] = int(request.GET['position'])
    form = RackItemForm(request.POST or None, rack=rack, initial=initial)
    if request.method == 'POST' and form.is_valid():
        item = form.save()
        messages.success(request, f'{item.display_name()} added to {rack.name}')
        return redirect('rack_layout', rack_id=rack.id)
    return _form_page(request, form, f'Add Device to {rack.name}')


@login_required
def edit_rack_item(request, item_id):
    '''Edits a device of a rack.'''
    item = get_object_or_404(RackItem, id=item_id, rack__homelab__user=request.user)
    form = RackItemForm(request.POST or None, instance=item, rack=item.rack)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, f'{item.display_name()} updated successfully')
        return redirect('rack_layout', rack_id=item.rack_id)
    return _form_page(request, form, 'Edit Device', delete=(
        f'/delete/rack_item/{item.id}/', 'Delete Device',
        f'You are about to remove {item.display_name()} from the rack. Do you want to proceed?'))


@login_required
def delete_rack_item(request, item_id):
    '''Removes a device from its rack.'''
    item = get_object_or_404(RackItem, id=item_id, rack__homelab__user=request.user)
    rack_id = item.rack_id
    item.delete()
    messages.success(request, f'{item.display_name()} removed')
    return redirect('rack_layout', rack_id=rack_id)


@login_required
def edit_rack_port(request, port_id):
    '''Edits status, connection and note of a port.'''
    port = get_object_or_404(RackPort, id=port_id, item__rack__homelab__user=request.user)
    form = RackPortForm(request.POST or None, instance=port)
    if request.method == 'POST' and form.is_valid():
        form.save()
        messages.success(request, f'Port {port.number} updated successfully')
        return redirect('rack_layout', rack_id=port.item.rack_id)
    return _form_page(request, form, f'Port {port.number} of {port.item.display_name()}')


@login_required
@require_POST
def save_rack_layout(request, rack_id):
    '''Saves device positions posted as {"items": [{"id": int, "position_u": int}, ...]}.'''
    rack = get_object_or_404(Rack, id=rack_id, homelab__user=request.user)

    try:
        payload = json.loads(request.body)
        positions = {entry['id']: entry['position_u'] for entry in payload['items']}
        rack.apply_layout(positions)
    except (ValueError, KeyError, TypeError) as error:
        message = str(error) if isinstance(error, LayoutError) else 'Malformed layout.'
        return JsonResponse({'ok': False, 'error': message}, status=400)

    return JsonResponse({'ok': True})
