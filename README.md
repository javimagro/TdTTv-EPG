# TdTWorld EPG

Publicación automatizada de guías EPG compactas, separadas por país, para
TdTWorld. Este repositorio contiene únicamente la configuración y las
herramientas necesarias para generar los datos EPG; el código de la aplicación
permanece en un repositorio privado independiente.

## Países publicados

- Alemania (`de`)
- España (`es`)
- Francia (`fr`)
- Italia (`it`)
- Portugal (`pt`)
- Reino Unido (`uk`)

Cada país se genera y distribuye de forma independiente en la rama `epg-data`:

```text
epg/<country>/epg.bin.gz
epg/<country>/guide.xml.gz
epg/<country>/fanart.bin.gz
epg/<country>/version.json
```

La aplicación consulta `version.json` y solo descarga el EPG y el manifiesto de
fanart del país activo. El manifiesto de imágenes es independiente para que su
descarga y precarga se hagan después de mostrar la pantalla principal.
Al cambiar de país descarga el correspondiente y lo conserva para el siguiente
arranque.

## Actualización

El workflow `Publish compact EPG` se ejecuta cada seis horas y también admite
ejecución manual. Valida los canales y la programación vigente de cada país
por separado, probando su fuente alternativa si la principal falla. Reino Unido
usa el código `uk` de IPTV-EPG.org en lugar de `gb`.

Para un país que no pueda actualizarse se conservan los cuatro archivos exactos
de su última publicación válida, incluida la fecha original del manifiesto.
La publicación se prepara en un directorio temporal y solo reemplaza la rama
`epg-data` cuando están completos los seis países y al menos uno se ha
actualizado. Si falta algún conjunto de datos anterior necesario o es inválido,
o fallan todas las fuentes, la rama publicada permanece intacta.

El resumen del workflow indica qué países se han actualizado y cuáles se han
conservado; los avisos registran la fuente que falló. Los datos retenidos no
se presentan como recién generados.
