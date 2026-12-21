'''Models for the web UI of the homelab operator.'''
import math
import os
import re
import requests
import socket
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.utils import timezone
from django.contrib.contenttypes.fields import GenericForeignKey
from django.contrib.contenttypes.models import ContentType

from .helpers.system import is_process_running

class UserProfile(models.Model):
    '''Model representing a user profile.'''
    user = models.OneToOneField('auth.User', on_delete=models.CASCADE, related_name='profile',
                                help_text='The user this profile belongs to')
    last_selected_homelab = models.ForeignKey('Homelab', on_delete=models.SET_NULL,
                                              null=True, blank=True,
                                              help_text='The last selected homelab for this user')
    show_wiki = models.BooleanField(default=True, help_text='Show or hide the wiki in the UI')
    show_networks = models.BooleanField(default=True, help_text='Show or hide networks in the UI')
    show_ingress = models.BooleanField(default=True,
                                       help_text='Show or hide ingress section in the UI')
    show_rack = models.BooleanField(default=True,
                                    help_text='Show or hide the rack section in the UI')
    #show_byte_buddies = models.BooleanField(default=True,
    #                                        help_text='Show or hide Byte Buddies in the UI')
    dark_mode = models.BooleanField(default=False,
                                    help_text='Enable Dark Mode (experimental)')
    # notifications = ...  # TODO: Implement notifications

    def __str__(self):
        return f"Profile of {self.user.username}"

    def get_notifications(self):
        '''Returns notifications for the user profile.'''
        maintenance_notifications = self.maintenance_schedules.filter(
            scheduled_date__gte=timezone.now() - timezone.timedelta(days=2),
            scheduled_date__lte=timezone.now() + timezone.timedelta(days=7),
        )

        return [{
            'title': 'Upcoming Maintenance Plan.',
            'date': s.scheduled_date,
            'content': s.title,} for s in maintenance_notifications]

class Server(models.Model):
    '''Model representing a server.'''
    name = models.CharField(max_length=100)
    ip_address = models.GenericIPAddressField(null=True, blank=True,
                                              help_text='IP address of the server')
    port = models.IntegerField(default=80, null=True, blank=True,
                               help_text='Will be used to check if the server is online')
    mac_address = models.CharField(max_length=17, null=True, blank=True)
    note = models.TextField(null=True, blank=True)
    network = models.ForeignKey('Network', on_delete=models.SET_NULL, null=True,
                                blank=True, related_name='servers')
    user = models.ForeignKey('auth.User', on_delete=models.CASCADE, null=True, blank=True)
    homelab = models.ForeignKey('Homelab', on_delete=models.CASCADE, null=True, blank=True,
                                related_name='servers')
    auto_wake = models.BooleanField(default=False,
                                    help_text='Automatically wake the server on access')
    # TODO Shutdown URL configuration (related_name): implement as shutdown_adapther, which can be
    # a ShutdownURLConfiguration, ShutdownSSLConfiguration, similar ...

    def __str__(self):
        return str(self.name)

    def wake(self):
        '''Sends a Wake-on-LAN magic packet to the server.'''
        if not self.mac_address:
            return 'No MAC address provided.'
        try:
            mac_bytes = bytes.fromhex(self.mac_address.replace(":", "").replace("-", ""))
            magic_packet = b'\xff' * 6 + mac_bytes * 16

            broadcast_address = os.getenv('BROADCAST_ADDRESS', '255.255.255.255')
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
                sock.sendto(magic_packet, (broadcast_address, 9))
            return False
        except Exception as e:
            return str(e)

    def shutdown(self):
        '''calls the shutdown URL of the server.'''
        # TODO move this implementation to ShutdownURLConfiguration model
        if not self.shutdown_url:
            return 'No shutdown URL provided.'
        if self.shutdown_url.all().count() > 1:
            return 'Multiple shutdown URLs provided.'
        shutdown_url = self.shutdown_url.all().first()
        if shutdown_url is None:
            return 'No shutdown URL configuration found.'

        try:
            response = requests.post(
                shutdown_url.url,
                headers=shutdown_url.headers,
                data=shutdown_url.data,
                timeout=10,
                verify=False,  # Disable SSL verification for testing or self-signed certificates
                )
            if response.status_code == 200:
                return False
            return f'Shutdown failed with status code: {response.status_code}'
        except requests.exceptions.ConnectTimeout as e:
            return f'Connection timed out: {str(e)}'
        except requests.exceptions.ConnectionError as e:
            return f'Connection error occurred: {str(e)}'
        except requests.RequestException as e:
            return f'Shutdown failed with status code: {str(e)}'
        except Exception as e:
            return f'Unknown error occurred: {str(e)}'

    def is_online(self):
        '''Checks if the server is online by attempting to connect to SSH.'''
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(1)
                sock.connect((self.ip_address, self.port))
            return True
        except (socket.timeout, socket.error):
            return False

class Service(models.Model):
    '''Model representing a service running on a server.'''
    name = models.CharField(max_length=100)
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name='services')
    endpoint = models.CharField(max_length=100, null=True, blank=True,
                                help_text='Domain or IP address of the service. Used for online checking.')
    port = models.IntegerField(default=80)
    url = models.URLField(null=True, blank=True,
                          help_text='URL to access the service, if applicable. Used to redirect to the service.')
    icon_url = models.URLField(null=True, blank=True)
    note = models.TextField(null=True, blank=True)

    def __str__(self):
        return f"{self.name} on {self.server.name}"

    def is_online(self):
        '''Checks if the service is online by attempting to connect to the endpoint (domain or IP) and port.'''
        if not self.endpoint:
            return 'No endpoint provided.'

        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.settimeout(1)
                sock.connect((self.endpoint, self.port))
            return True
        except (socket.timeout, socket.error):
            return False

class Network(models.Model):
    '''Model representing a network.'''
    name = models.CharField(max_length=20)
    subnet = models.CharField(max_length=20, null=True, blank=True,
                              help_text='Subnet of the network, e.g. 192.168.1.0/24')
    note = models.TextField(null=True, blank=True)
    user = models.ForeignKey('auth.User', on_delete=models.CASCADE, null=True, blank=True)
    homelab = models.ForeignKey('Homelab', on_delete=models.CASCADE, null=True, blank=True,
                                related_name='networks')

    def __str__(self):
        return str(self.name)

class WOLSchedule(models.Model):
    '''Model representing a Wake-on-LAN schedule.'''
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name='wol_schedules')
    schedule_time = models.DateTimeField()
    type = models.CharField(max_length=10,
                                   choices=[
                                       ('WAKE', 'WAKE'),
                                       ('SHUTDOWN', 'SHUTDOWN'),
                                       ])
    repeat_type = models.CharField(max_length=10,
                                   choices=[
                                       ('daily', 'Daily'),
                                       ('weekly', 'Weekly'),
                                       ('monthly', 'Monthly'),
                                       ], null=True, blank=True)
    note = models.TextField(null=True, blank=True)
    user = models.ForeignKey('auth.User', on_delete=models.CASCADE, null=True, blank=True)
    enabled = models.BooleanField(default=True, help_text='Enable or disable the WOL schedule')
    repeat = models.BooleanField(default=False, help_text='Repeat the WOL schedule')
    logs = models.TextField(null=True, blank=True, default='',
                            help_text='Logs of the WOL schedule execution')
    enable_log = models.BooleanField(default=True,
                                     help_text='Enable or disable logging for the WOL schedule')

    def __str__(self):
        return f"WOL for {self.server.name} at {self.schedule_time}"

class ShutdownURLConfiguration(models.Model):
    '''Model representing a shutdown URL configuration.'''
    name = models.CharField(max_length=100)
    url = models.URLField(max_length=300)
    headers = models.JSONField(null=True, blank=True)
    data = models.TextField(null=True, blank=True)
    server = models.ForeignKey(Server, on_delete=models.CASCADE, related_name='shutdown_url')

    def __str__(self):
        return str(self.name)

    def is_valid(self):
        '''Checks if the shutdown URL is valid by sending a test request.'''
        pass

class Homelab(models.Model):
    '''Model representing a homelab.'''
    name = models.CharField(max_length=100)
    description = models.TextField(null=True, blank=True)
    user = models.ForeignKey('auth.User', on_delete=models.CASCADE, null=True, blank=True,
                             related_name='homelabs')

    def __str__(self):
        return str(self.name)

class Wiki(models.Model):
    '''Model representing a wiki page for a homelab.'''
    title = models.CharField(max_length=100)
    description = models.TextField(null=True, blank=True)
    public = models.BooleanField(default=False, help_text='Make the wiki accessible public')
    show_network_graph = models.BooleanField(default=True,
                                             help_text='Show a network graph in the wiki')
    show_servers = models.BooleanField(default=True, help_text='Show servers in the wiki')
    show_services = models.BooleanField(default=True, help_text='Show services in the wiki')
    homelab = models.ForeignKey('Homelab', on_delete=models.CASCADE,
                                related_name='wiki')  # Homelab expected to only have one wiki
    pinned_servers = models.ManyToManyField(Server, blank=True,
                                            help_text='Servers pinned to the wiki for quick access')
    pinned_services = models.ManyToManyField(Service, blank=True,
                                             help_text='Services pinned to the wiki for quick access')

    def __str__(self):
        return f"Wiki for {self.homelab.name}" if self.homelab else "Dangling Wiki"

class ServerUptimeStatistic(models.Model):
    '''Model representing server uptime statistics.
    matrix is a 7x24 matrix storing uptime statistics for each hour of the week:
        {
            "0": { # Day 0 (Monday)
                "0": [0.0, 1], # Hour 0 (00:00) - 0.0% uptime, 1 data point
                "1": [0.0, 1], # Hour 1 (01:00) - 0.0% uptime, 1 data point
                ...,
                "23": [0.0, 1] # Hour 23 (23:00) - 0.0% uptime, 1 data point
                },
            "1": { # Day 1 (Tuesday)
                ...
                },
            ...
        }
    '''
    server = models.ForeignKey('Server', on_delete=models.CASCADE, unique=True,
                               related_name='uptime_statistic')
    matrix = models.JSONField(default={"not":"initialized"})  # stores 7×24 matrix as nested lists/dict
    initialized = models.BooleanField(default=False)
    last_updated = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Uptime statistics for {self.server.name}"

    def initialize_matrix(self):
        '''Initializes the uptime matrix with zeros.'''
        self.matrix = {str(day): {str(hour): [0.0, 0] for hour in range(24)} for day in range(7)}
        self.initialized = True
        self.save()

    def update_uptime(self, day: int, hour: int, is_online: bool):
        '''Increments the uptime for a specific day and hour.'''
        if not self.initialized:
            self.initialize_matrix()

        if str(day) in self.matrix and 0 <= hour < 24:
            p_old, n = self.matrix[str(day)][str(hour)]
            p_new = (p_old * n + int(is_online)) / (n + 1)
            self.matrix[str(day)][str(hour)][0] = p_new
            self.matrix[str(day)][str(hour)][1] += 1
            self.save()
        else:
            raise ValueError("Invalid day or hour for uptime matrix.")

    def get_probability_matrix(self):
        '''Returns the probability matrix as a 7x24 list.'''
        DAY_NAMES = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
        return [(DAY_NAMES[day], [(hour, self.matrix[str(day)][str(hour)][0]) for hour in range(24)]) for day in range(7)]

class AppState(models.Model):
    '''Singleton model representing the state of the application.'''
    last_cron = models.DateTimeField(blank=True, null=True)
    last_exceptipon = models.DateTimeField(blank=True, null=True)
    exception = models.TextField(default='',)

    def nginx_status(self):
        '''Returns the status of the nginx ingress.'''
        pid_file = '/var/run/nginx_ingress.pid'

        if os.path.exists(pid_file):
            with open(pid_file, 'r') as f:
                pid = f.read().strip()
            return is_process_running(pid_file)
        return False

    def time_since_last_cron(self):
        '''Returns the time since the last cron execution as a timedelta.'''
        if self.last_cron:
            return timezone.now() - self.last_cron
        return None
    
    def time_since_last_cron_str(self):
        '''Returns the time since the last cron execution as a string.'''
        time_since = self.time_since_last_cron()
        if not time_since:
            return None

        total_seconds = int(time_since.total_seconds())
        hours, remainder = divmod(total_seconds, 3600)
        minutes, seconds = divmod(remainder, 60)
        return f"{hours}h {minutes}m {seconds}s"

    def state(self):
        '''Returns the state of the application as string.'''
        if self.last_exceptipon:
            if self.last_exceptipon > timezone.now() - timezone.timedelta(minutes=60 * 24):
                return 'Error'

        if not self.nginx_status():
            return 'NGINX'

        time_since = self.time_since_last_cron()
        if time_since:
            if time_since.total_seconds() <= 60 * 10:
                return 'OK'
            else:
                return 'Degraded'

        return 'Inactive'

    def clear(self):
        '''Clears the state of the application.'''
        self.last_cron = None
        self.exception = ''
        self.last_exceptipon = None
        self.save()

    def add_exception(self, exception):
        '''Adds an exception to the application state.'''
        if not self.exception:
            self.exception = ''
        self.exception += f"{timezone.now()}: {exception}\n"
        self.last_exceptipon = timezone.now()
        self.save()

    def save(self, *args, **kwargs):
        self.pk = 1  # Always use primary key 1
        super().save(*args, **kwargs)

    @classmethod
    def load(cls):
        obj, created = cls.objects.get_or_create(pk=1)
        return obj

    @classmethod
    def ensure_exists(cls):
        '''Ensures that the singleton AppState instance exists.'''
        cls.objects.get_or_create(pk=1)
        return cls.load()

    class Meta:
        verbose_name = "App State"
        verbose_name_plural = "App State"

class Ingress(models.Model):
    '''Model representing an ingress rule for service forwarding.'''
    FORWARD_TYPE_CHOICES = [
        ('PROXY', 'Proxy Pass'),
        ('REDIRECT', '301 Redirect'),
    ]

    name = models.CharField(max_length=100, help_text='Human-readable name for this rule')
    hostname = models.CharField(max_length=100, help_text='Hostname to match (e.g., service.lan)')
    path_prefix = models.CharField(max_length=200, default='/',
                                  help_text='Path prefix to match (e.g., /api/)')
    target_service = models.ForeignKey(Service, on_delete=models.CASCADE,
                                     related_name='ingresses',
                                     help_text='Service to forward requests to')
    forward_type = models.CharField(max_length=10, choices=FORWARD_TYPE_CHOICES, 
                                  default='PROXY')
    priority = models.IntegerField(default=100,
                                 help_text='Lower numbers have higher priority')
    homelab = models.ForeignKey('Homelab', on_delete=models.CASCADE,
                              null=True, blank=True, related_name='ingresses')
    user = models.ForeignKey('auth.User', on_delete=models.CASCADE, 
                           null=True, blank=True)
    preserve_host = models.BooleanField(default=True,
                                      help_text='Preserve original Host header')
    strip_path_prefix = models.BooleanField(default=False,
                                          help_text='Remove path prefix before forwarding')
    enabled = models.BooleanField(default=True, 
                                 help_text='Enable or disable this ingress rule')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['priority', 'hostname', 'path_prefix']

    def __str__(self):
        return f"{self.hostname}{self.path_prefix} -> {self.target_service}"

    def get_target_url(self):
        '''Get the full target URL for this rule.'''
        service = self.target_service
        url = service.url or service.endpoint or service.server.ip_address

        if url:
            if not url.startswith(('http://', 'https://')):
                url = f'http://{url}'

            return f'{url}:{service.port}/'

class MaintenancePlan(models.Model):
    '''Model representing a maintenance plan for servers or services.'''
    PRIORITY_CHOICES = [
        ('LOW', 'Low'),
        ('MEDIUM', 'Medium'),
        ('HIGH', 'High'),
        ('CRITICAL', 'Critical'),
    ]
    title = models.CharField(max_length=100, help_text='Title of the maintenance plan')
    description = models.TextField(null=True, blank=True,
                                   help_text='Description of the maintenance plan')
    assignee = models.ForeignKey(UserProfile, on_delete=models.CASCADE,
                                 related_name='maintenance_schedules')

    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    instance = GenericForeignKey('content_type', 'object_id')

    scheduled_date = models.DateField(help_text='When the maintenance is scheduled')
    repeat_interval = models.IntegerField(default=0,
                                          help_text='Repeat interval in days (0 for no repeat)')

    priority = models.CharField(max_length=10, choices=PRIORITY_CHOICES, default='MEDIUM')

    homelab = models.ForeignKey('Homelab', on_delete=models.CASCADE,
                                related_name='maintenance_plans')

    def __str__(self):
        return f"{self.title}"

    class Meta:
        ordering = ['-scheduled_date']

class MaintenanceReport(models.Model):
    '''Model representing a report for a maintenance task.'''
    RESULT_CHOICES = [
        ('OK', 'OK'),
        ('NOT_OK', 'Not OK'),
        ('REMARK', 'Remark'),
        ('ERROR', 'Error'),
        ('BLOCKED', 'Blocked'),
        ('SKIPPED', 'Skipped'),
        ('CANCELLED', 'Cancelled'),
        ('UNKNOWN', 'Unknown'),
    ]
    certifier = models.ForeignKey(
        UserProfile,
        on_delete=models.CASCADE,
        related_name='maintenance_reports',
        help_text='User who certified the maintenance task'
    )
    result = models.CharField(
        max_length=15,
        choices=RESULT_CHOICES,
        default='OK',
        help_text='Result of the maintenance task'
    )
    maintenance_plan = models.ForeignKey(
        MaintenancePlan,
        on_delete=models.SET_NULL,
        related_name='reports',
        null=True, blank=True,
    )
    date = models.DateTimeField(auto_now_add=True,
                                help_text='Date of the maintenance task')
    notes = models.TextField(null=True, blank=True,
                             help_text='Additional notes about the maintenance task')

class LayoutError(ValueError):
    '''Raised when a rack layout is invalid. The message is meant for the user.'''

class Rack(models.Model):
    '''Model representing a physical rack of a homelab. U1 is the bottom slot.'''
    name = models.CharField(max_length=100)
    height_u = models.PositiveSmallIntegerField(
        default=12, validators=[MinValueValidator(1), MaxValueValidator(60)],
        help_text='Height of the rack in rack units (U)')
    note = models.TextField(null=True, blank=True)
    homelab = models.ForeignKey('Homelab', on_delete=models.CASCADE, related_name='racks')
    user = models.ForeignKey('auth.User', on_delete=models.CASCADE, null=True, blank=True)

    class Meta:
        ordering = ['name', 'id']

    def __str__(self):
        return str(self.name)

    def u_numbers(self):
        '''Returns the slot numbers from top to bottom.'''
        return list(range(self.height_u, 0, -1))

    def is_free(self, position_u, height_u, exclude_item_id=None):
        '''Checks whether a device of height_u fits at position_u without overlapping.'''
        if position_u is None or position_u < 1 or position_u + height_u - 1 > self.height_u:
            return False
        top_u = position_u + height_u - 1
        for item in self.items.exclude(id=exclude_item_id):
            if item.position_u is not None and \
                    item.position_u <= top_u and position_u <= item.top_u:
                return False
        return True

    def free_position(self, height_u, exclude_item_id=None):
        '''Returns the highest bottom position where a device of height_u fits, or None.'''
        for position_u in range(self.height_u - height_u + 1, 0, -1):
            if self.is_free(position_u, height_u, exclude_item_id):
                return position_u
        return None

    def apply_layout(self, positions):
        '''Moves devices to new bottom positions ({item_id: position_u}) in one transaction.

        Devices that are not mentioned keep their position. Raises LayoutError and saves
        nothing if a device is unknown, a position is invalid, or devices would overlap.
        '''
        items = {item.id: item for item in self.items.all()}
        layout = {item_id: item.position_u for item_id, item in items.items()}
        for item_id, position_u in positions.items():
            if item_id not in items:
                raise LayoutError(f'Device {item_id} is not part of this rack.')
            if not isinstance(position_u, int) or isinstance(position_u, bool):
                raise LayoutError('Positions must be whole numbers.')
            layout[item_id] = position_u

        spans = []
        for item_id, position_u in layout.items():
            item = items[item_id]
            if position_u is None:
                continue
            top_u = position_u + item.height_u - 1
            if position_u < 1 or top_u > self.height_u:
                raise LayoutError(f'{item.display_name()} does not fit at U{position_u}.')
            for other, other_bottom, other_top in spans:
                if position_u <= other_top and other_bottom <= top_u:
                    raise LayoutError(
                        f'{item.display_name()} would overlap {other.display_name()}.')
            spans.append((item, position_u, top_u))

        with transaction.atomic():
            for item_id, position_u in positions.items():
                RackItem.objects.filter(id=item_id).update(position_u=position_u)

class RackItem(models.Model):
    '''Model representing a device mounted in a rack.'''
    TYPE_CHOICES = [
        ('SERVER', 'Server'),
        ('PATCHFIELD', 'Patch panel'),
        ('SWITCH', 'Switch'),
        ('FIREWALL', 'Firewall'),
        ('ROUTER', 'Router'),
        ('OTHER', 'Other'),
    ]
    DEFAULT_COLORS = {
        'SERVER': '#607d8b',
        'PATCHFIELD': '#9e9e9e',
        'SWITCH': '#1976d2',
        'FIREWALL': '#c62828',
        'ROUTER': '#2e7d32',
        'OTHER': '#795548',
    }
    DEFAULT_PORT_COUNTS = {'PATCHFIELD': 24, 'SWITCH': 24}

    rack = models.ForeignKey(Rack, on_delete=models.CASCADE, related_name='items')
    item_type = models.CharField(max_length=10, choices=TYPE_CHOICES, default='SERVER')
    name = models.CharField(max_length=100, blank=True, default='',
                            help_text='Optional when linked to a server')
    color = models.CharField(max_length=7, blank=True, default='',
                             help_text='Color of the device in the rack drawing')
    height_u = models.PositiveSmallIntegerField(
        default=1, validators=[MinValueValidator(1), MaxValueValidator(60)],
        help_text='Height of the device in rack units (U)')
    position_u = models.PositiveSmallIntegerField(
        null=True, blank=True, validators=[MinValueValidator(1)],
        help_text='Bottom-most slot of the device (U1 is the bottom of the rack). '
                  'Leave empty to use the highest free slot.')
    server = models.ForeignKey('Server', on_delete=models.SET_NULL, null=True, blank=True,
                               related_name='rack_items',
                               help_text='Link this device to an existing server (optional)')
    port_count = models.PositiveSmallIntegerField(
        default=0, validators=[MaxValueValidator(96)], help_text='Number of ports')
    note = models.TextField(null=True, blank=True)

    class Meta:
        ordering = ['-position_u']

    def __str__(self):
        return self.display_name()

    def display_name(self):
        '''Returns the name, the linked server's name or the device type.'''
        if self.name:
            return self.name
        if self.server:
            return self.server.name
        return self.get_item_type_display()

    def display_color(self):
        '''Returns the color or the default color of the device type.'''
        return self.color or self.DEFAULT_COLORS.get(self.item_type, '#607d8b')

    def text_color(self):
        '''Returns black or white, whichever is readable on display_color.'''
        color = self.display_color()
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
            return '#fff'

        def channel(value):
            value = int(value, 16) / 255
            return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4

        luminance = 0.2126 * channel(color[1:3]) + 0.7152 * channel(color[3:5]) + \
            0.0722 * channel(color[5:7])
        return '#000' if luminance > 0.179 else '#fff'

    @property
    def top_u(self):
        '''Top-most slot occupied by the device.'''
        return self.position_u + self.height_u - 1

    @property
    def grid_row_start(self):
        '''CSS grid row of the device's top edge (row 1 is the top slot of the rack).'''
        return self.rack.height_u - self.top_u + 1

    @property
    def port_rows(self):
        '''Number of rows the ports are drawn in.'''
        return 1 if self.port_count <= 24 else 2

    @property
    def port_columns(self):
        '''Number of columns the ports are drawn in.'''
        return math.ceil(self.port_count / self.port_rows)

    def clean(self):
        if self.position_u is None:
            raise ValidationError({'position_u':
                f'No free space in this rack for a {self.height_u}U device.'})
        if not self.rack.is_free(self.position_u, self.height_u, exclude_item_id=self.pk):
            raise ValidationError({'position_u':
                'This position is outside the rack or overlaps another device.'})

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        self.sync_ports()

    def sync_ports(self):
        '''Creates missing ports 1..port_count and removes ports above port_count.'''
        self.ports.filter(number__gt=self.port_count).delete()
        existing = set(self.ports.values_list('number', flat=True))
        RackPort.objects.bulk_create([
            RackPort(item=self, number=number)
            for number in range(1, self.port_count + 1) if number not in existing])

class RackPort(models.Model):
    '''Model representing a port of a rack device. Port-to-port links are symmetric.'''
    STATUS_CHOICES = [
        ('UNCONNECTED', 'Unconnected'),
        ('CONNECTED', 'Connected'),
        ('RESERVED', 'Reserved'),
        ('FAULTY', 'Faulty'),
    ]

    item = models.ForeignKey(RackItem, on_delete=models.CASCADE, related_name='ports')
    number = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='UNCONNECTED')
    connected_port = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True,
                                       related_name='+',
                                       help_text='Port this port is cabled to')
    connected_item = models.ForeignKey(RackItem, on_delete=models.SET_NULL, null=True,
                                       blank=True, related_name='+',
                                       help_text='Device this port is connected to')
    connected_server = models.ForeignKey('Server', on_delete=models.SET_NULL, null=True,
                                         blank=True, related_name='+',
                                         help_text='Server this port is connected to')
    note = models.CharField(max_length=200, blank=True, default='')

    class Meta:
        ordering = ['item', 'number']
        constraints = [
            models.UniqueConstraint(fields=['item', 'number'], name='unique_rack_port_number'),
        ]

    def __str__(self):
        return f'{self.item.rack.name} / {self.item.display_name()} · Port {self.number}'

    def target_label(self):
        '''Returns a short label of what this port is connected to, or an empty string.'''
        if self.connected_port:
            return f'{self.connected_port.item.display_name()} · Port {self.connected_port.number}'
        if self.connected_item:
            return self.connected_item.display_name()
        if self.connected_server:
            return self.connected_server.name
        return ''

    def tooltip(self):
        '''Returns the hover text of the port.'''
        text = f'Port {self.number} · {self.get_status_display()}'
        target = self.target_label()
        if target:
            text += f' → {target}'
        if self.note:
            text += f' · {self.note}'
        return text

    def save(self, *args, **kwargs):
        old_partner_id = RackPort.objects.filter(pk=self.pk).values_list(
            'connected_port_id', flat=True).first() if self.pk else None
        has_target = self.connected_port_id or self.connected_item_id or self.connected_server_id
        if has_target and self.status == 'UNCONNECTED':
            self.status = 'CONNECTED'
        super().save(*args, **kwargs)

        unlinked = {'connected_port': None, 'status': 'UNCONNECTED'}
        if old_partner_id and old_partner_id != self.connected_port_id:
            RackPort.objects.filter(pk=old_partner_id, connected_port_id=self.pk).update(**unlinked)
        if self.connected_port_id:
            # Free the partner: nobody else may point at it, and it may not point elsewhere.
            RackPort.objects.filter(connected_port_id=self.connected_port_id).exclude(
                pk=self.pk).update(**unlinked)
            third_id = RackPort.objects.filter(pk=self.connected_port_id).values_list(
                'connected_port_id', flat=True).first()
            if third_id and third_id != self.pk:
                RackPort.objects.filter(pk=third_id).update(**unlinked)
            partner = RackPort.objects.filter(pk=self.connected_port_id)
            partner.update(connected_port=self.pk, connected_item=None, connected_server=None)
            # A new link connects the partner; an existing link keeps its status (e.g. Faulty).
            if old_partner_id != self.connected_port_id:
                partner.update(status='CONNECTED')
            else:
                partner.filter(status='UNCONNECTED').update(status='CONNECTED')
