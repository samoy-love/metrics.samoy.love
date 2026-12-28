# Расписание обновления CS2 на Linux

Для правила `cs2-render-game-update-stuck` нужен срок, который Steam назначил
сам. На Linux этот срок иногда наступает через шесть часов после выхода игры.
На Windows HLAE запускает игру в обход обычного запуска Steam. Порог для
Windows остаётся равным 30 минутам.

В контейнере `cs2-render` таймер раз в минуту передаёт два числа уже
установленному node_exporter через его каталог textfile. Прочитать файл игры
может только дочерний процесс от пользователя `render`. В метрики попадают
время проверки и срок следующей загрузки по часам Unix. Ноль вместо срока
означает отсутствие подтверждённой отсрочки, в том числе при ошибке чтения.

Логика совпадает с `linux_scheduled` в обновляторе игры. Проверяем, нужна ли
новая версия, не идёт ли загрузка (бит 1024) и указано ли будущее время
`ScheduledAutoUpdate`. Правило сохраняет исходный порог в три часа для Linux,
если расписание отсутствует, истекло или не проверялось четыре минуты.
При повторном переносе суммарное ожидание ограничено 12 часами от появления
обновления. В обоих случаях условие должно продержаться пять минут.

## Установка

Скопируйте три файла `server/cs2-steam-schedule.*` в отдельную папку
контейнера `cs2-render`. Из этой папки выполните от root

```sh
install -m 0644 cs2-steam-schedule.py /usr/local/lib/
install -m 0644 cs2-steam-schedule.service cs2-steam-schedule.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now cs2-steam-schedule.timer
systemctl start cs2-steam-schedule.service
cat /var/lib/prometheus/node-exporter/cs2_steam_schedule.prom
```

В Prometheus через минуту проверьте
`time() - cs2_steam_checked_timestamp_seconds{instance="cs2-render"}`.
В штатном режиме разница меньше двух минут. Для отката выполните
`systemctl disable --now cs2-steam-schedule.timer`. После четырёх минут
правило перестанет учитывать старый срок.
