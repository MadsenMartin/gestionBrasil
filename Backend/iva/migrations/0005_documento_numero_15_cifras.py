import django.core.validators
from django.db import migrations, models


class AlterarCampoUsadoPorVista(migrations.AlterField):
    """
    PostgreSQL no deja cambiar el tipo de una columna que usa una vista. Borra la vista, altera el
    campo y la recrea igual, con sus permisos (los ODBC y el MCP la leen con el usuario reportes).
    La definición sale de la propia base, porque VIEWS.sql puede no estar al día.
    Todo corre en la transacción de la migración: si algo falla, no cambia nada.
    """
    VISTA = 'db_total'

    def database_forwards(self, app_label, schema_editor, from_state, to_state):
        if schema_editor.connection.vendor != 'postgresql':
            return super().database_forwards(app_label, schema_editor, from_state, to_state)

        with schema_editor.connection.cursor() as cursor:
            cursor.execute('SELECT pg_get_viewdef(to_regclass(%s))', [self.VISTA])
            definicion = cursor.fetchone()[0]
            if definicion:
                cursor.execute("""
                    SELECT p.privilege_type, CASE WHEN p.grantee = 0 THEN 'PUBLIC' ELSE quote_ident(r.rolname) END
                    FROM pg_class c CROSS JOIN LATERAL aclexplode(c.relacl) p LEFT JOIN pg_roles r ON r.oid = p.grantee
                    WHERE c.oid = to_regclass(%s) AND p.grantee <> c.relowner""", [self.VISTA])
                permisos = cursor.fetchall()
                cursor.execute(f'DROP VIEW {self.VISTA}')  # sin CASCADE: si algo más dependiera de ella, falla

            super().database_forwards(app_label, schema_editor, from_state, to_state)

            if definicion:
                cursor.execute(f'CREATE VIEW {self.VISTA} AS {definicion}')
                for permiso, rol in permisos:
                    cursor.execute(f'GRANT {permiso} ON {self.VISTA} TO {rol}')


class Migration(migrations.Migration):

    dependencies = [
        ('iva', '0004_documento_chave_de_acesso'),
    ]

    operations = [
        AlterarCampoUsadoPorVista(
            model_name='documento',
            name='numero',
            field=models.BigIntegerField(validators=[django.core.validators.MaxValueValidator(999999999999999)]),
        ),
    ]
