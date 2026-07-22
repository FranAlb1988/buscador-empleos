# Buscador de Empleos — Chile

Aplicación local que busca ofertas laborales **activas** para el cargo que indiques,
consultando en vivo portales establecidos y confiables:

| Portal | Método | Detalle de la oferta |
|---|---|---|
| LinkedIn | API pública de invitados | Se carga al abrir la oferta |
| Computrabajo Chile | Lectura del sitio | Se carga al abrir la oferta |
| Trabajando.cl | API del portal | Se carga al abrir la oferta |
| GetOnBrd (empleos tech) | API oficial | Incluido de inmediato |

## Cómo usarla

Doble clic en **`Buscador de Empleos.bat`**. Se abre el navegador en
`http://127.0.0.1:5178`, y la aplicación busca automáticamente el último cargo
consultado (la primera vez, "Ingeniero Eléctrico"). Cada apertura o búsqueda
consulta los portales en vivo, por lo que solo se muestran ofertas vigentes.

- **Prioridad**: primero Santiago / Región Metropolitana (incluye híbridas en Santiago),
  luego remotas, luego el resto de Chile. Dentro de cada grupo, las más recientes primero.
- **Filtros**: por modalidad (Santiago/RM, remoto, híbrido) y por portal.
- **Postular**: el botón «Postular en el portal» abre la oferta original en el sitio
  oficial del portal; la postulación nunca se hace en esta aplicación.

## Publicar en internet (Render, gratis)

El proyecto incluye `render.yaml`, por lo que se despliega automáticamente:

1. Crear un repositorio en GitHub y subir esta carpeta.
2. En [render.com](https://render.com) → **New → Blueprint** → conectar el repositorio.
3. Render lee `render.yaml` y publica la app en una URL `https://buscador-empleos-XXXX.onrender.com`.

Advertencias del plan gratuito:
- El servicio "duerme" tras 15 min sin uso; la primera visita después tarda ~1 minuto en despertar.
- LinkedIn y Computrabajo pueden bloquear consultas desde IPs de servidores en la nube;
  si eso ocurre, esas fuentes aparecerán como "sin respuesta" y la app seguirá funcionando
  con las demás.

## Notas

- LinkedIn se consulta con filtro de últimos 30 días; los demás portales solo listan
  ofertas vigentes.
- Se eliminan ofertas duplicadas entre portales (mismo título y empresa).
- Laborum.cl e Indeed bloquean consultas automatizadas (protección Cloudflare),
  por lo que no están incluidos.
- Requiere Python 3 con `flask`, `requests` y `beautifulsoup4`
  (el .bat los instala automáticamente si faltan).
