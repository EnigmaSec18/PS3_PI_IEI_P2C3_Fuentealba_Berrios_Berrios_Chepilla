from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand

from flota.taxonomy import RBAC_ROLES

DEMO_USERS = [
    ("admin_ti", "Administrador", "TI Vilas Motors", "Administrador TI", True, True),
    ("planificador", "Planificador", "Flota Norte", "Planificador", False, False),
    ("jefe_taller", "Jefe de Taller", "Alto Hospicio", "Jefe de Taller", False, False),
    ("tecnico", "Técnico", "Terreno SGI", "Técnico de Taller", False, False),
    ("gerencia", "Gerencia", "Operaciones", "Gerencia", False, False),
]


def seed_rbac_users(password: str = "Vilas2026!") -> int:
    groups = {}
    for role in RBAC_ROLES:
        g, _ = Group.objects.get_or_create(name=role)
        groups[role] = g

    created_count = 0
    for username, first, last, role, is_staff, is_super in DEMO_USERS:
        user, created = User.objects.get_or_create(
            username=username,
            defaults={
                "first_name": first,
                "last_name": last,
                "is_staff": is_staff,
                "is_superuser": is_super,
                "is_active": True,
            },
        )
        if created:
            user.set_password(password)
            user.save()
            created_count += 1
        user.groups.set([groups[role]])
    return created_count


class Command(BaseCommand):
    help = "Crea los 5 grupos RBAC y usuarios iniciales del sistema SGI Vilas Motors (clave por defecto: Vilas2026!)."

    def handle(self, *args, **options):
        created = seed_rbac_users()
        self.stdout.write(
            self.style.SUCCESS(
                f"Usuarios RBAC listos ({created} creados). Clave inicial: Vilas2026! (admin_ti, planificador, jefe_taller, tecnico, gerencia)."
            )
        )
