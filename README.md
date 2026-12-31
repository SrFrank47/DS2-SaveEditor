# DS2-SaveEditor

Editor local y de código abierto para partidas guardadas (`checkpoint.dat`) de **Death Stranding 2: On The Beach (PS5)**, con interfaz web oscura inspirada en el HUD del juego e integración directa vía red local (LAN) con **GarlicSaveMgr**.

Escrito en **Python puro (cero dependencias externas)**: descomprime/recomprime bloques LZ4, detecta automáticamente la clave XOR de cada guardado y recalcula el hash de integridad **MD5 (`XOR 0x06`)** exigido por Decima Engine.

---

## Características principales

* **Contenedor Decima automático:** detecta la clave XOR y la tabla de bloques en guardados manuales, autoguardados y puntos de control, recomprimiendo únicamente los bloques modificados.
* **Integridad MD5 (`XOR 0x06`) garantizada:** valida el hash original al cargar y lo recalcula automáticamente al exportar o subir cambios para evitar avisos de datos dañados en la PS5.
* **44 instalaciones:** edición individual o masiva ("Solo descubiertas" o "Todas las instalaciones") de los 6 materiales (**Cristales quirales, Resinas, Metales, Cerámicas, Químicos y Aleaciones especiales**) y nivel de conexión.
* **Jugador y mundo:** edición de **Cristales quirales que lleva Sam encima** (`0x58FF61E3`), **Likes** de NPCs, otros portadores y otorgados (`0x202659D5`), reloj del juego (`0x3926C2C4`) y tiempo jugado.
* **Integración directa con GarlicSaveMgr (LAN):** conecta por IP local a tu PS5, lista los guardados de `PPSA02015`, descarga `checkpoint.dat`, crea una copia de seguridad local automática en `backups/`, sube el archivo editado y **desmonta automáticamente** el contenedor.
* **Inspector de secciones Decima:** visualiza el directorio interno de secciones del guardado (`ID`, offset, tamaño y versión).

---

## Instalación y uso

### Opción A: Versión portable para Windows (recomendada)

1. Descarga `DS2-SaveEditor-vX.Y.Z-win64-portable.zip` desde la sección **[Releases](../../releases)**.

2. *(Opcional)* Comprueba la integridad del archivo contra `SHA256SUMS.txt`:

   ```powershell
   Get-FileHash .\DS2-SaveEditor-v1.0.0-win64-portable.zip -Algorithm SHA256
   ```

3. Descomprime la carpeta completa y ejecuta **`DS2_SaveEditor.bat`** (no requiere tener Python instalado en el equipo).

4. Se abrirá automáticamente `http://127.0.0.1:8747` en tu navegador.

### Opción B: Ejecutar desde código fuente (Python 3.10+)

Al no usar librerías de terceros, no necesitas entorno virtual ni `pip install`:

```powershell
git clone https://github.com/SrFrank47/DS2-SaveEditor.git
cd DS2-SaveEditor
python app.py
```

---

## Recomendaciones de seguridad al editar partidas

1. **Usa siempre un Guardado manual (`sdimg_MANUALSAVE0`):** aunque el editor soporta autoguardados y puntos de control, los guardados manuales evitan que el juego sobrescriba tus cambios.
2. **Cierra Death Stranding 2 en la PS5** antes de subir un guardado modificado mediante GarlicSaveMgr.
3. **Conserva una copia original:** el modo LAN crea automáticamente un respaldo fechado en `backups/` antes de sobrescribir el slot en la consola.
4. **Desmontaje obligatorio:** si subes el archivo manualmente desde la web de GarlicSaveMgr, recuerda pulsar **Desmontar** antes de abrir el juego (el botón **ENVIAR A PS5** de DS2-SaveEditor realiza este desmontaje automáticamente).

---

## Empaquetar tu propia versión portable

El proyecto incluye `build_portable.py`, que descarga el runtime oficial **Python Embeddable (PSF)** y genera `dist/DS2-SaveEditor-Portable.zip` listo para distribuir sin compiladores externos:

```powershell
python build_portable.py
```

---

## Seguridad y verificación del paquete portable

Para evitar falsos positivos en antivirus y VirusTotal típicos de ejecutables empaquetados sin firma digital (como PyInstaller/Nuitka), la distribución portable para Windows incluye únicamente:

* El runtime oficial **Python Embeddable** descargado directamente desde `python.org` (firmado digitalmente por la **Python Software Foundation**).

* El código fuente `.py` y los archivos web (`HTML/CSS/JS`) auditables en texto plano, sin binarios compilados propios ni dependencias de terceros.

* Un lanzador transparente **`DS2_SaveEditor.bat`**.

* Cada Release incluye **`SHA256SUMS.txt`** para verificar la integridad del `.zip`.

* Si Windows muestra un aviso inicial de SmartScreen al abrir `DS2_SaveEditor.bat` por ser un archivo descargado de internet, puedes comprobar el hash del `.zip` o revisar el contenido del `.bat` con cualquier editor de texto antes de ejecutarlo.

---

## Agradecimientos y licencia

* Documentación del formato de contenedor y secciones de Decima Engine basada en la investigación de **[ds2-peko-check](https://github.com/binsento-netizen/ds2-peko-check)** y **HZDCoreEditor**.
* Integración LAN compatible con **GarlicSaveMgr** para PS5.
* Distribuido bajo licencia **GNU General Public License v3.0 o posterior (`GPL-3.0-or-later`)**. Consulta el archivo [`LICENSE`](LICENSE) para más detalles.