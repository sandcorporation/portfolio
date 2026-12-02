# 파기 원장 (#91)

보유 기간 삭제(`services/retention.py`)는 sandcorp-kit `privacy.retention` 정책이다. 문의 1년 삭제와 제안서 열람 기록의 IP·User-Agent 1년 뒤 비우기를 `pdf_worker`가 하루 한 번(또는 `manage.py prune_personal_data`로 지금) 돌린다. 지울 때마다 키트가 **원장에 먼저 한 줄을 적고**(실패하면 아무것도 지우지 않는다), 같은 트랜잭션에서 지우고 감사 행·`PurgedSubject` 행을 남긴다.

원장은 DB 밖의 추가 전용 폴더다. 백업에서 DB를 되살려도 원장은 그대로라서, 이미 지운 사람을 알아채고 다시 지울 수 있다. 줄에는 개인정보가 없다(모델 이름·기본 키·정책 이름·동작·시각).

## 구성

| 항목 | 값 |
|---|---|
| 컨테이너 안 경로 | `/var/lib/portfolio/purge` (`PURGE_LEDGER_ROOT`, 기본값) — 원장 파일은 그 아래 `_purge-ledger/<날짜>.jsonl` |
| 호스트 폴더 | `PURGE_LEDGER_DIR`, 기본 `/data/portfolio/purge` (`docker-compose.prod.yml`의 `worker` 볼륨) |
| 소유자·권한 | uid 1000(이미지의 `app` 사용자)·gid 1000, `0750` |
| 쓰는 컨테이너 | `worker`만(`web`은 마운트하지 않는다) |
| 바인딩 | `config/settings.py`의 `SANDCORP_KIT["SLOTS"]`·`["ADAPTERS"]` — 슬롯 `privacy.ledger`는 테넌트 바인딩이 없어 설정이 바인딩이다. DB에 쓰는 `manage.py kit_slots bind …`는 **필요 없다** |

`storage.backend` 슬롯도 설정에 묶여 있다(키트 0.4.0의 파기가 파일이 없어도 저장소 슬롯을 불러온다). 이 사이트는 키트 저장소에 아무것도 올리지 않으므로 `…/purge/files`는 빈 채로 남는다.

## 운영 할 일 (이 PR의 main 병합 직전)

1. 호스트 폴더 만들기:

   ```sh
   sudo install -d -o 1000 -g 1000 -m 0750 /data/portfolio/purge
   ```

   다른 경로를 쓰면 같은 명령으로 만들고 `.env`에 `PURGE_LEDGER_DIR=<경로>`를 적는다(컨테이너 안 경로는 그대로).
2. 이 폴더를 DB 백업과 **다른 곳**에도 복사되게 한다(호스트의 기존 백업 일정에 더하거나 별도 복사). DB 백업과 같은 곳에만 있으면 원장의 뜻이 없다.
3. 병합·배포: 배포가 `migrate`를 돌려 `kit_jobs`·`kit_storage`·`kit_privacy` 표가 생긴다(전부 새 표).
4. 배포 뒤 확인:

   ```sh
   docker compose exec -T worker python manage.py kit_slots list     # privacy.ledger → local / main / settings
   docker compose exec -T worker python manage.py prune_personal_data  # 밀려 있던 만료 건을 지금 처리
   ls -l /data/portfolio/purge/_purge-ledger/                          # 오늘 날짜 .jsonl
   ```

   원장 쓰기가 실패하면(폴더 없음·권한) `prune_personal_data`가 오류로 끝나고 아무것도 지우지 않는다. 워커 로그에는 `retention prune failed`가 남고 10분마다 다시 시도한다.

값이 비밀인 항목은 없다.

## 백업 복원 뒤

복원한 DB는 파기 전 상태일 수 있다. 원장을 읽어 같은 파기를 되풀이한다(이미 된 줄은 건너뛴다):

```sh
docker compose exec -T worker python manage.py kit_privacy reapply-purges --ledger /var/lib/portfolio/purge
```

(복원 직후 워터마크가 원장 끝보다 뒤처지면 키트 `/readyz`가 막힌다고 하지만, 이 사이트는 `/readyz`를 걸지 않는다 — 복원 절차에서 위 명령을 직접 돌린다.)

## 규칙을 바꿀 때

기간은 `services/retention.py`의 `INQUIRY_KEEP`·`PROPOSAL_VIEW_LOG_KEEP`이고, 방침 문구(`services/legal.py` 4번)가 그 값에서 나온다. 바꾸면 `EFFECTIVE_ON`도 같은 PR에서 올린다.
