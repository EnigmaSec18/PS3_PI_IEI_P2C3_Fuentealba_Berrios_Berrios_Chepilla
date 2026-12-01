from django import forms
from django.core.exceptions import ValidationError

from .models import Equipo
from .taxonomy import SITE_COORDS, TAXONOMY


class AltaEquipoForm(forms.ModelForm):
    horometro_total = forms.IntegerField(
        initial=0,
        disabled=True,
        required=False,
        label="Horómetro Inicial (Bloqueado en 0 h)",
    )

    class Meta:
        model = Equipo
        fields = [
            "codigo_interno", "ppu", "marca", "modelo",
            "categoria", "subcategoria", "subtipo",
            "pauta_horas", "sucursal", "cuadrilla",
        ]

    def clean_codigo_interno(self):
        return self.cleaned_data["codigo_interno"].strip().upper()

    def clean_marca(self):
        return self.cleaned_data["marca"].strip().upper()

    def clean_modelo(self):
        return self.cleaned_data["modelo"].strip().upper() or "ESTÁNDAR"

    def clean_ppu(self):
        return self.cleaned_data["ppu"].strip().upper()

    def clean(self):
        cleaned = super().clean()
        cat = cleaned.get("categoria")
        sub = cleaned.get("subcategoria")
        subtipo = cleaned.get("subtipo")
        if cat and sub and subtipo and subtipo not in TAXONOMY.get(cat, {}).get(sub, []):
            raise ValidationError(
                "La combinación Categoría / Subcategoría / Subtipo no pertenece a la taxonomía oficial."
            )
        return cleaned

    def save(self, commit=True):
        instance = super().save(commit=False)
        # Regla de negocio estricta: equipo nuevo siempre inicia en 0 horas en Bodega
        instance.horometro_total = 0
        instance.horas_ciclo = 0
        instance.horas_mes = 0
        instance.arrendado = False
        instance.activo = True
        bodega = (
            "Bodega Sucursal Arica"
            if instance.sucursal == "Sucursal Arica"
            else "Bodega Casa Matriz Alto Hospicio"
        )
        instance.faena = bodega
        instance.latitud, instance.longitud = SITE_COORDS[bodega]
        if commit:
            instance.save()
        return instance


class ActualizarHorometroForm(forms.Form):
    equipo_id = forms.IntegerField()
    nueva_lectura = forms.IntegerField(min_value=0)
    horas_mes = forms.IntegerField(min_value=0)
