"""Taxonomía jerárquica oficial de 4 Categorías y coordenadas GPS verificadas."""

TAXONOMY = {
    "Maquinaria de Manipulación y Elevación": {
        "Grúas Horquilla": ["Diésel", "Gas", "Eléctricas"],
        "Equipos de Trabajo en Altura": ["Alza Hombres", "Plataformas Tijera"],
        "Manipuladores Telescópicos": ["Estándar"],
    },
    "Generación de Energía y Apoyo Operativo": {
        "Generadores Eléctricos": [
            "Baja (6–22 kVA)",
            "Mediana (33–91 kVA)",
            "Alta (115–545 kVA)",
        ],
        "Iluminación y Torres de Luz": ["Luminarias", "Luminarias Solar"],
        "Equipos de Taller y Compresión": ["Compresores", "Soldadores"],
    },
    "Movimiento de Tierra y Construcción": {
        "Excavación y Carga": [
            "Retroexcavadoras",
            "Excavadoras",
            "Minicargadores",
            "Cargadores Frontales",
        ],
        "Compactación y Pavimentación": ["Rodillos", "Motoniveladoras"],
    },
    "Transporte, Camiones y Ramplas": {
        "Vehículos Livianos y Utilitarios": ["Camionetas", "Furgones", "Minibuses"],
        "Camiones Pesados y Especiales": [
            "Camión Pluma",
            "Pluma Auxiliar",
            "Camión Tolva",
            "Camión Aljibe",
            "Tracto Camión",
            "Camión Especial / Plano",
        ],
        "Arrastre y Semirremolques": ["Cama Baja", "Semirremolque", "Rampla"],
    },
}

SUCURSALES = [
    ("Casa Matriz Alto Hospicio", "Casa Matriz Alto Hospicio"),
    ("Sucursal Arica", "Sucursal Arica"),
]

CUADRILLAS = [
    ("Cuadrilla Norte", "Cuadrilla Norte"),
    ("Cuadrilla Faena Alta", "Cuadrilla Faena Alta"),
    ("Cuadrilla Puerto", "Cuadrilla Puerto"),
    ("Cuadrilla Taller", "Cuadrilla Taller"),
]

TURNOS = [
    ("Día", "Turno Día"),
    ("Noche", "Turno Noche"),
    ("24x7", "Continuo 24x7"),
]

PAUTAS_HORAS = [
    (250, "Cada 250 horas"),
    (500, "Cada 500 horas"),
    (1000, "Cada 1.000 horas"),
    (2000, "Cada 2.000 horas"),
]

# Coordenadas reales en Región de Tarapacá y Región de Arica y Parinacota
SITE_COORDS = {
    "Faena Minera Collahuasi": (-20.9914, -68.6386),
    "Faena Salar Grande": (-21.1919, -69.9906),
    "Parque Industrial ZOFRI / Iquique": (-20.2204, -70.1391),
    "Obra Ruta 5 Pozo Almonte": (-20.2567, -69.7860),
    "Puerto de Arica": (-18.4746, -70.2979),
    "Obra Vial Alto Hospicio": (-20.2685, -70.1047),
    "Bodega Casa Matriz Alto Hospicio": (-20.2741, -70.0971),
    "Bodega Sucursal Arica": (-18.4680, -70.2910),
}

RBAC_ROLES = [
    "Administrador TI",
    "Planificador",
    "Jefe de Taller",
    "Técnico de Taller",
    "Gerencia",
]

RBAC_PERMISSIONS = {
    "Administrador TI": {"create_machine", "manage_contracts", "update_horometro", "close_ot", "decommission"},
    "Planificador": {"create_machine", "manage_contracts", "update_horometro", "decommission"},
    "Jefe de Taller": {"update_horometro", "close_ot", "decommission"},
    "Técnico de Taller": {"update_horometro", "close_ot"},
    "Gerencia": set(),  # Solo lectura
}
