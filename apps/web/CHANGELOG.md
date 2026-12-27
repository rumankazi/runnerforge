# Changelog

## [1.19.0](https://github.com/rumankazi/runnerforge/compare/web-v1.18.0...web-v1.19.0) (2026-12-27)


### Features

* **infra:** metrics and alerts for the slot ledger ([#459](https://github.com/rumankazi/runnerforge/issues/459)) ([61d8c48](https://github.com/rumankazi/runnerforge/commit/61d8c48e03e2267d11040c33ec001116d251984a))

## [1.18.0](https://github.com/rumankazi/runnerforge/compare/web-v1.17.0...web-v1.18.0) (2026-12-24)


### Features

* **runner-image:** build on Ubuntu 24.04 so setup-python works ([#455](https://github.com/rumankazi/runnerforge/issues/455)) ([a8e8a63](https://github.com/rumankazi/runnerforge/commit/a8e8a63970f1bc1e3dd471cb301a63d8e3461e9d))

## [1.17.0](https://github.com/rumankazi/runnerforge/compare/web-v1.16.0...web-v1.17.0) (2026-12-24)


### Features

* **orchestrator:** enforce runner limits with the slot ledger ([#452](https://github.com/rumankazi/runnerforge/issues/452)) ([61aa479](https://github.com/rumankazi/runnerforge/commit/61aa4795b1c1607d30f0be35eb2a66b6191125bf))

## [1.16.0](https://github.com/rumankazi/runnerforge/compare/web-v1.15.0...web-v1.16.0) (2026-12-24)


### Features

* **deps:** update web deps (minor) ([#444](https://github.com/rumankazi/runnerforge/issues/444)) ([cf8c060](https://github.com/rumankazi/runnerforge/commit/cf8c0602a73eecd14cccaf1fc66e9e4f8e520c8c))


### Bug Fixes

* **orchestrator:** start a new VM for unlimited installations' jobs left without one ([#447](https://github.com/rumankazi/runnerforge/issues/447)) ([168ab9e](https://github.com/rumankazi/runnerforge/commit/168ab9e8908a4a3d8c3c679162fcfa45d6e0a9d9))

## [1.15.0](https://github.com/rumankazi/runnerforge/compare/web-v1.14.0...web-v1.15.0) (2026-12-23)


### Features

* **deps:** update web deps (minor) ([#414](https://github.com/rumankazi/runnerforge/issues/414)) ([074ef1c](https://github.com/rumankazi/runnerforge/commit/074ef1c4d1c4a195df00d670d70e4e4586f4ed38))
* **orchestrator:** read tenant limits written by other versions ([#402](https://github.com/rumankazi/runnerforge/issues/402)) ([82325e3](https://github.com/rumankazi/runnerforge/commit/82325e35fb190420d92863329577826a936c7891))
* **orchestrator:** slot ledger in shadow mode ([#408](https://github.com/rumankazi/runnerforge/issues/408)) ([aabe3d6](https://github.com/rumankazi/runnerforge/commit/aabe3d635b202de4a9b292cd41bd7e4e0786e808))
* **runner-image:** ship essential libraries and tools for jobs ([#419](https://github.com/rumankazi/runnerforge/issues/419)) ([adce8fa](https://github.com/rumankazi/runnerforge/commit/adce8faae9b18c05c68b88c883239fdac386a29c))


### Bug Fixes

* **deps:** lock file maintenance ([#411](https://github.com/rumankazi/runnerforge/issues/411)) ([7acd5df](https://github.com/rumankazi/runnerforge/commit/7acd5dfee28cb2edde5ca8cfd725879da5f4230f))
* **deps:** lock file maintenance ([#416](https://github.com/rumankazi/runnerforge/issues/416)) ([d702e2a](https://github.com/rumankazi/runnerforge/commit/d702e2a860ec6f2c5eb2bf219bb5cb154ac6c51a))
* **deps:** lock file maintenance ([#418](https://github.com/rumankazi/runnerforge/issues/418)) ([71e46ac](https://github.com/rumankazi/runnerforge/commit/71e46ac99a72a501104eed8c69c9deeb8ab3351a))
* **deps:** lock file maintenance ([#427](https://github.com/rumankazi/runnerforge/issues/427)) ([adae279](https://github.com/rumankazi/runnerforge/commit/adae2795e6e42e32a2b0517248e1c46b50851fc6))
* **deps:** lock file maintenance ([#429](https://github.com/rumankazi/runnerforge/issues/429)) ([6c6d7c1](https://github.com/rumankazi/runnerforge/commit/6c6d7c15e4549b52abaa3fd89a88c525993e40c0))
* **deps:** lock file maintenance ([#434](https://github.com/rumankazi/runnerforge/issues/434)) ([74d8875](https://github.com/rumankazi/runnerforge/commit/74d88752255b46b1c1176827011c6409a0517acc))
* **deps:** lock file maintenance ([#440](https://github.com/rumankazi/runnerforge/issues/440)) ([30ee1a2](https://github.com/rumankazi/runnerforge/commit/30ee1a238c87ebe3d77e19c801587965c3e5e94a))
* **deps:** update web deps (patch) ([#407](https://github.com/rumankazi/runnerforge/issues/407)) ([671586f](https://github.com/rumankazi/runnerforge/commit/671586fd7a9baa9e6fd187c9b10255a3fbda920f))
* **deps:** update web deps (patch) ([#410](https://github.com/rumankazi/runnerforge/issues/410)) ([5eb2724](https://github.com/rumankazi/runnerforge/commit/5eb2724c38dd020c5d883f4c8fa1d59d8c68d728))
* **deps:** update web deps (patch) ([#412](https://github.com/rumankazi/runnerforge/issues/412)) ([ece6e7b](https://github.com/rumankazi/runnerforge/commit/ece6e7b50c3c772ed3f9bab9f9dad246a041f5f5))
* **orchestrator:** count a VM busy for serial logging when GitHub says its runner is ([#397](https://github.com/rumankazi/runnerforge/issues/397)) ([496209a](https://github.com/rumankazi/runnerforge/commit/496209a34fc448859b8061ed5ad41b586d1b67ae))
* **orchestrator:** keep Docker and containerd storage on the data disk ([#423](https://github.com/rumankazi/runnerforge/issues/423)) ([df2d2b9](https://github.com/rumankazi/runnerforge/commit/df2d2b982fa5bbb7579cfc479bbab775cbb93cb1))
* **orchestrator:** pick up a newly promoted runner image without a restart ([#421](https://github.com/rumankazi/runnerforge/issues/421)) ([79f4fef](https://github.com/rumankazi/runnerforge/commit/79f4fef90991f9ea26e3500a4412d64725aeb306))

## [1.14.0](https://github.com/rumankazi/runnerforge/compare/web-v1.13.0...web-v1.14.0) (2026-11-07)


### Features

* **deps:** update web deps (minor) ([#392](https://github.com/rumankazi/runnerforge/issues/392)) ([f2d257a](https://github.com/rumankazi/runnerforge/commit/f2d257ade9f43dafc15fdf6428d262e192b5d57a))
* **infra:** admit by the tenant registry in production ([#361](https://github.com/rumankazi/runnerforge/issues/361)) ([80b9e72](https://github.com/rumankazi/runnerforge/commit/80b9e7202aea79837a788dcab569ba1b5f586c60))
* **infra:** alert when serial logging isn't turned off ([#395](https://github.com/rumankazi/runnerforge/issues/395)) ([0c9937f](https://github.com/rumankazi/runnerforge/commit/0c9937fe83c297e4e8c21da9ac691cf87a464b1f))
* **infra:** bind the apply account to the prod-infra environment subject ([#384](https://github.com/rumankazi/runnerforge/issues/384)) ([4884f95](https://github.com/rumankazi/runnerforge/commit/4884f95979afd2c6ee8c0fd64348ba51b617aa0c))
* **infra:** check the control default compute account stays disabled ([#387](https://github.com/rumankazi/runnerforge/issues/387)) ([da14152](https://github.com/rumankazi/runnerforge/commit/da141525b019b75710cfa2b596cc5a93a72c6cf6))
* **infra:** control Terraform reader role for the plan account ([#388](https://github.com/rumankazi/runnerforge/issues/388)) ([fdc817f](https://github.com/rumankazi/runnerforge/commit/fdc817f45df824eb74c556ced6c88670c89323cc))
* **infra:** drop the apply account's path-bound WIF binding ([#385](https://github.com/rumankazi/runnerforge/issues/385)) ([2bdea60](https://github.com/rumankazi/runnerforge/commit/2bdea60e1634e653352dda35fec52621708436da))
* **infra:** orchestrator and CI access to the pool, scope link, audit alerts ([#382](https://github.com/rumankazi/runnerforge/issues/382)) ([5b74545](https://github.com/rumankazi/runnerforge/commit/5b745456ad21a38f5e30ae47a614a1b33fad9c3e))
* **infra:** pool ceilings, DNS query logging and log-volume alerts ([#380](https://github.com/rumankazi/runnerforge/issues/380)) ([5c58623](https://github.com/rumankazi/runnerforge/commit/5c58623fd5c91a3d19b4be974cf5437b2a8c4d67))
* **infra:** pool project network in its own Terraform target ([#375](https://github.com/rumankazi/runnerforge/issues/375)) ([571d4a1](https://github.com/rumankazi/runnerforge/commit/571d4a17ff71b50841e84f177d765b6c493076f8))
* **infra:** remove the pool's hand grants with member_remove ([#386](https://github.com/rumankazi/runnerforge/issues/386)) ([3098ae5](https://github.com/rumankazi/runnerforge/commit/3098ae5922c038ce314f8afe9e2c6e85e22d0ce1))
* **infra:** the plan account reads control through its reader role only ([#390](https://github.com/rumankazi/runnerforge/issues/390)) ([2002ccd](https://github.com/rumankazi/runnerforge/commit/2002ccd81dd8f2ea076786e3261bd61ecc3b6206))
* **orchestrator:** clean up after installations GitHub cuts off ([#370](https://github.com/rumankazi/runnerforge/issues/370)) ([225ac3b](https://github.com/rumankazi/runnerforge/commit/225ac3bb6ca30c9f244e493780a3401d8b5ca264))


### Bug Fixes

* **deps:** lock file maintenance ([#359](https://github.com/rumankazi/runnerforge/issues/359)) ([b499706](https://github.com/rumankazi/runnerforge/commit/b49970632a5283e7557405d4a994fc75abf49877))
* **deps:** update web deps (patch) ([#373](https://github.com/rumankazi/runnerforge/issues/373)) ([06ca4b4](https://github.com/rumankazi/runnerforge/commit/06ca4b47acd2a397a1cce106197575b2948f73bf))
* **deps:** update web deps (patch) to v16.17.9 ([#368](https://github.com/rumankazi/runnerforge/issues/368)) ([debc9bb](https://github.com/rumankazi/runnerforge/commit/debc9bb9ff1e06f5b59b994ace53b59b5fdb2e9c))
* **deps:** update web deps (patch) to v16.18.1 ([#394](https://github.com/rumankazi/runnerforge/issues/394)) ([01f27d4](https://github.com/rumankazi/runnerforge/commit/01f27d46990c30204181998f526a4745f641eb1f))
* **deps:** update web deps (patch) to v16.4.5 ([#389](https://github.com/rumankazi/runnerforge/issues/389)) ([d601450](https://github.com/rumankazi/runnerforge/commit/d601450bdf59a140e40168e1211e9bd144c8de28))

## [1.13.0](https://github.com/rumankazi/runnerforge/compare/web-v1.12.0...web-v1.13.0) (2026-11-01)


### Features

* **infra:** orphans-deleted metric on the Reconciler dashboard ([#358](https://github.com/rumankazi/runnerforge/issues/358)) ([7b22824](https://github.com/rumankazi/runnerforge/commit/7b228248842b46b2979766b852b557f3825df47f))
* **orchestrator:** reconciler deletes orphan VMs ([#355](https://github.com/rumankazi/runnerforge/issues/355)) ([26f0fbe](https://github.com/rumankazi/runnerforge/commit/26f0fbe5943861d416faa9e9d602f4e31548bf3a))

## [1.12.0](https://github.com/rumankazi/runnerforge/compare/web-v1.11.0...web-v1.12.0) (2026-11-01)


### Features

* **infra:** Reconciler section on the Orchestrator Health dashboard ([#354](https://github.com/rumankazi/runnerforge/issues/354)) ([98d1fdf](https://github.com/rumankazi/runnerforge/commit/98d1fdf0fe25ae9c1dd07ac59171d269b3d0a5b6))
* **orchestrator:** reconciler starts deferred jobs as capacity frees ([#351](https://github.com/rumankazi/runnerforge/issues/351)) ([5558db9](https://github.com/rumankazi/runnerforge/commit/5558db958dcf7935b0ae609c55be9fa9a5c526a5))

## [1.11.0](https://github.com/rumankazi/runnerforge/compare/web-v1.10.0...web-v1.11.0) (2026-11-01)


### Features

* **infra:** alert on job store write failures ([#331](https://github.com/rumankazi/runnerforge/issues/331)) ([8138ca3](https://github.com/rumankazi/runnerforge/commit/8138ca3ec4df68d2a153a07da898cfaf8c5e6fae))
* **infra:** schedule the job-record reconciler every 5 minutes ([#335](https://github.com/rumankazi/runnerforge/issues/335)) ([2585def](https://github.com/rumankazi/runnerforge/commit/2585def635962d3adcf927ac9e1c0bfad90207d6))
* **orchestrator:** reconcile job records with GitHub and GCE ([#333](https://github.com/rumankazi/runnerforge/issues/333)) ([69e2ee7](https://github.com/rumankazi/runnerforge/commit/69e2ee7cfac881cf542d04451759db2fce8d5b4c))
* **orchestrator:** registry admission and tenant limits behind ADMISSION ([#344](https://github.com/rumankazi/runnerforge/issues/344)) ([f4ddecc](https://github.com/rumankazi/runnerforge/commit/f4ddecce726afd4b2cf75eec8505a4d9ce554b04))
* **orchestrator:** runnerforge-admin command for the tenant registry ([#342](https://github.com/rumankazi/runnerforge/issues/342)) ([4a1dea9](https://github.com/rumankazi/runnerforge/commit/4a1dea939d677959e4a0b6f6d35558e084127f7a))
* **orchestrator:** tenant registry from installation events, in shadow mode ([#337](https://github.com/rumankazi/runnerforge/issues/337)) ([fe8614c](https://github.com/rumankazi/runnerforge/commit/fe8614c797d8daf0274e695b21a41f0885b992aa))
* **orchestrator:** write per-job records at every lifecycle point ([#328](https://github.com/rumankazi/runnerforge/issues/328)) ([4669b28](https://github.com/rumankazi/runnerforge/commit/4669b28e5874fb1a8891b4a2d0e54fd1532ec093))


### Bug Fixes

* **infra:** exact values on the dashboard's per-run count charts ([#349](https://github.com/rumankazi/runnerforge/issues/349)) ([c14bcbc](https://github.com/rumankazi/runnerforge/commit/c14bcbcdf68d4630a467432b3409ea08cc951a09))
* **orchestrator:** skip readiness samples when GitHub's clock disagrees ([#345](https://github.com/rumankazi/runnerforge/issues/345)) ([1ff20d9](https://github.com/rumankazi/runnerforge/commit/1ff20d91282f6750eb9efe4cdfc5d0a0cc1a6a5b))

## [1.10.0](https://github.com/rumankazi/runnerforge/compare/web-v1.9.0...web-v1.10.0) (2026-10-30)


### Features

* **infra:** Firestore job store for ADR-018 (R1) ([#324](https://github.com/rumankazi/runnerforge/issues/324)) ([5152243](https://github.com/rumankazi/runnerforge/commit/515224370d39b75908a6c6d05683c541b351e944))
* **web:** enable per-version preview URLs ([#318](https://github.com/rumankazi/runnerforge/issues/318)) ([8a771ea](https://github.com/rumankazi/runnerforge/commit/8a771eaf37b5dea91e888e572c39b74e4e7ffbb5))
* **web:** static export for Cloudflare Workers static assets ([#315](https://github.com/rumankazi/runnerforge/issues/315)) ([5cb03c2](https://github.com/rumankazi/runnerforge/commit/5cb03c299f5d1bcba5dbf028aa948633330d8f34))

## [1.9.0](https://github.com/rumankazi/runnerforge/compare/web-v1.8.0...web-v1.9.0) (2026-10-28)


### Features

* **infra/terraform:** alert when every queued job is rejected by label policy ([#313](https://github.com/rumankazi/runnerforge/issues/313)) ([628831b](https://github.com/rumankazi/runnerforge/commit/628831ba3c513783414d471ac28c3fe9d097f289))

## [1.8.0](https://github.com/rumankazi/runnerforge/compare/web-v1.7.1...web-v1.8.0) (2026-10-28)


### Features

* **infra/terraform:** lost-webhook alert counts queued outcomes, not VM creations ([#309](https://github.com/rumankazi/runnerforge/issues/309)) ([c6f9231](https://github.com/rumankazi/runnerforge/commit/c6f92313c422ee6479a6bf14de00b9fe4761fe8d))


### Bug Fixes

* **orchestrator:** bound the gone-VM preemption cross-check ([#312](https://github.com/rumankazi/runnerforge/issues/312)) ([ed01108](https://github.com/rumankazi/runnerforge/commit/ed0110865fc98ab58f440344e3849e876b0ca904))
* **orchestrator:** sweep decides on the VM's runner, not the job it was booted for ([#307](https://github.com/rumankazi/runnerforge/issues/307)) ([bf82f11](https://github.com/rumankazi/runnerforge/commit/bf82f1136c931dca1e64ca68640a77201ab518c2))

## [1.7.1](https://github.com/rumankazi/runnerforge/compare/web-v1.7.0...web-v1.7.1) (2026-10-26)


### Bug Fixes

* **deps:** lock file maintenance ([#280](https://github.com/rumankazi/runnerforge/issues/280)) ([f954ebd](https://github.com/rumankazi/runnerforge/commit/f954ebd0d16cac66771df40d72d19e249a5dffc7))
* **deps:** update dependency python to v3.15.2 ([#281](https://github.com/rumankazi/runnerforge/issues/281)) ([9b2507c](https://github.com/rumankazi/runnerforge/commit/9b2507c765398989a132883b57b580136edaa827))
* **deps:** update web deps (patch) ([#276](https://github.com/rumankazi/runnerforge/issues/276)) ([1e06aad](https://github.com/rumankazi/runnerforge/commit/1e06aadbcdfaf77061e63fda231311b0654f0278))

## [1.7.0](https://github.com/rumankazi/runnerforge/compare/web-v1.6.1...web-v1.7.0) (2026-10-23)


### Features

* **deps:** update web deps (minor) ([#254](https://github.com/rumankazi/runnerforge/issues/254)) ([4c61837](https://github.com/rumankazi/runnerforge/commit/4c618372b3bb70b100d8056b9cbc0214a61bd27c))


### Bug Fixes

* **deps:** lock file maintenance ([#221](https://github.com/rumankazi/runnerforge/issues/221)) ([50dd3e4](https://github.com/rumankazi/runnerforge/commit/50dd3e4cf477dfa811b39777544474bd391aaf15))
* **deps:** update dependency fumadocs-mdx to v15.4.9 ([#261](https://github.com/rumankazi/runnerforge/issues/261)) ([77dcbef](https://github.com/rumankazi/runnerforge/commit/77dcbef67d916ae9ffa115908c08df5540889258))

## [1.6.1](https://github.com/rumankazi/runnerforge/compare/web-v1.6.0...web-v1.6.1) (2026-10-07)


### Bug Fixes

* **deps:** update web deps (patch) ([#241](https://github.com/rumankazi/runnerforge/issues/241)) ([03ae04d](https://github.com/rumankazi/runnerforge/commit/03ae04d956b177f0cc35c170aed253041bde2d4f))

## [1.6.0](https://github.com/rumankazi/runnerforge/compare/web-v1.5.3...web-v1.6.0) (2026-09-19)


### Features

* **deps:** update dependency fumadocs-mdx to v15.4.1 ([#230](https://github.com/rumankazi/runnerforge/issues/230)) ([f2ad948](https://github.com/rumankazi/runnerforge/commit/f2ad9485ea8029db45a16234a1985469868e6905))

## [1.5.3](https://github.com/rumankazi/runnerforge/compare/web-v1.5.2...web-v1.5.3) (2026-09-18)


### Bug Fixes

* **deps:** update web deps (patch) to v16.15.6 ([#233](https://github.com/rumankazi/runnerforge/issues/233)) ([0700e83](https://github.com/rumankazi/runnerforge/commit/0700e8398263a8c2810deb1d669d4a72ea56e765))
* **deps:** update web deps (patch) to v16.15.7 ([#237](https://github.com/rumankazi/runnerforge/issues/237)) ([ab2f295](https://github.com/rumankazi/runnerforge/commit/ab2f295fd10eb34f90df64f357821da463ec9d5e))
* **deps:** update web deps (patch) to v16.15.8 ([#238](https://github.com/rumankazi/runnerforge/issues/238)) ([57f3236](https://github.com/rumankazi/runnerforge/commit/57f32369c24bcfe819377c43b9d30b0a5ffb195c))

## [1.5.2](https://github.com/rumankazi/runnerforge/compare/web-v1.5.1...web-v1.5.2) (2026-09-03)


### Bug Fixes

* **deps:** update web deps (patch) ([#228](https://github.com/rumankazi/runnerforge/issues/228)) ([182feb1](https://github.com/rumankazi/runnerforge/commit/182feb145395e24aed93857a8c99001182c3aba0))

## [1.5.1](https://github.com/rumankazi/runnerforge/compare/web-v1.5.0...web-v1.5.1) (2026-08-27)


### Bug Fixes

* **deps:** update web deps (patch) to v16.15.1 ([#219](https://github.com/rumankazi/runnerforge/issues/219)) ([63d9fdc](https://github.com/rumankazi/runnerforge/commit/63d9fdc8bda7136062882ea2129d22b860bb657f))
* **deps:** update web deps (patch) to v16.15.2 ([#226](https://github.com/rumankazi/runnerforge/issues/226)) ([4e1c884](https://github.com/rumankazi/runnerforge/commit/4e1c884867432beb2414766f45fb4cce2c106953))
* **deps:** update web deps (patch) to v16.3.3 ([#224](https://github.com/rumankazi/runnerforge/issues/224)) ([a1180b3](https://github.com/rumankazi/runnerforge/commit/a1180b3b44f04f5b5454a45c3e11ac0bf41168c7))

## [1.5.0](https://github.com/rumankazi/runnerforge/compare/web-v1.4.2...web-v1.5.0) (2026-08-22)


### Features

* **deps:** update web deps (minor) ([#214](https://github.com/rumankazi/runnerforge/issues/214)) ([8d80781](https://github.com/rumankazi/runnerforge/commit/8d80781533a93089d72713a9116a49728d90f5f9))

## [1.4.2](https://github.com/rumankazi/runnerforge/compare/web-v1.4.1...web-v1.4.2) (2026-08-21)


### Bug Fixes

* **deps:** lock file maintenance ([#199](https://github.com/rumankazi/runnerforge/issues/199)) ([64eff3d](https://github.com/rumankazi/runnerforge/commit/64eff3d35c13745744883d4d15316e031722e72d))
* **deps:** lock file maintenance ([#210](https://github.com/rumankazi/runnerforge/issues/210)) ([e8ec4fe](https://github.com/rumankazi/runnerforge/commit/e8ec4fe638957924882a9556df01b25117157a7b))
* **deps:** update web deps (patch) to v16.14.5 ([#212](https://github.com/rumankazi/runnerforge/issues/212)) ([a9df6c5](https://github.com/rumankazi/runnerforge/commit/a9df6c52fdb700974107da83ba04fb56170a24da))
* **deps:** update web deps (patch) to v16.3.2 ([#215](https://github.com/rumankazi/runnerforge/issues/215)) ([c2a61e1](https://github.com/rumankazi/runnerforge/commit/c2a61e1d6b3e58b0e79c7359f0748ec1860d2ffd))

## [1.4.1](https://github.com/rumankazi/runnerforge/compare/web-v1.4.0...web-v1.4.1) (2026-08-14)


### Bug Fixes

* **deps:** lock file maintenance ([#186](https://github.com/rumankazi/runnerforge/issues/186)) ([917838e](https://github.com/rumankazi/runnerforge/commit/917838e28093ad6e316f618d5b9c549bc074275a))
* **deps:** update web deps (patch) ([#198](https://github.com/rumankazi/runnerforge/issues/198)) ([3ef3a4e](https://github.com/rumankazi/runnerforge/commit/3ef3a4ed55fe63d092766b368b7977539fb66097))

## [1.4.0](https://github.com/rumankazi/runnerforge/compare/web-v1.3.2...web-v1.4.0) (2026-08-09)


### Features

* **deps:** update web deps (minor) ([#177](https://github.com/rumankazi/runnerforge/issues/177)) ([e3928f7](https://github.com/rumankazi/runnerforge/commit/e3928f78b73b110869f8e959f7cefa2f0fa8cdd5))


### Bug Fixes

* **deps:** lock file maintenance ([#170](https://github.com/rumankazi/runnerforge/issues/170)) ([56bf5ce](https://github.com/rumankazi/runnerforge/commit/56bf5ce8a1fff1489fa26db784e6aa4744318495))
* **deps:** lock file maintenance ([#172](https://github.com/rumankazi/runnerforge/issues/172)) ([debbf66](https://github.com/rumankazi/runnerforge/commit/debbf66b2d563d7f379e2ea7d44ae239da279ae8))
* **deps:** lock file maintenance ([#176](https://github.com/rumankazi/runnerforge/issues/176)) ([7bedc8c](https://github.com/rumankazi/runnerforge/commit/7bedc8c00249c7792bfad6327ea6d48cbd7e270a))
* **deps:** lock file maintenance ([#181](https://github.com/rumankazi/runnerforge/issues/181)) ([3c353a6](https://github.com/rumankazi/runnerforge/commit/3c353a6a5b8f0607f3500b84b8f0113cfdf1c26b))
* **deps:** update web deps (patch) ([#169](https://github.com/rumankazi/runnerforge/issues/169)) ([9c2e54e](https://github.com/rumankazi/runnerforge/commit/9c2e54e59944276bbe02d97de92d6298db0de17a))
* **deps:** update web deps (patch) to v16.10.4 ([#166](https://github.com/rumankazi/runnerforge/issues/166)) ([c03e1ce](https://github.com/rumankazi/runnerforge/commit/c03e1ce87a400063159650be384469e04f3dd661))
* **deps:** update web deps (patch) to v16.10.7 ([#173](https://github.com/rumankazi/runnerforge/issues/173)) ([bf43e39](https://github.com/rumankazi/runnerforge/commit/bf43e39f57110f1910e3488a67025609f77e3041))
* **deps:** update web deps (patch) to v16.2.10 ([#175](https://github.com/rumankazi/runnerforge/issues/175)) ([e87cc33](https://github.com/rumankazi/runnerforge/commit/e87cc33ef8320265fd6b5d42923db535f8d122d4))
* **deps:** update web deps (patch) to v16.2.11 ([#183](https://github.com/rumankazi/runnerforge/issues/183)) ([cf09e84](https://github.com/rumankazi/runnerforge/commit/cf09e84b55dd89f50c6ed3205af7e79061f66373))
* **web:** clear transitive audit advisories, move auditing to a schedule ([#187](https://github.com/rumankazi/runnerforge/issues/187)) ([8fd3d14](https://github.com/rumankazi/runnerforge/commit/8fd3d14977b7ce96f667d2a1736df87cb8f1c373))

## [1.3.2](https://github.com/rumankazi/runnerforge/compare/web-v1.3.1...web-v1.3.2) (2026-06-16)


### Bug Fixes

* **deps:** lock file maintenance ([#156](https://github.com/rumankazi/runnerforge/issues/156)) ([e8f51d6](https://github.com/rumankazi/runnerforge/commit/e8f51d66e95b06a171aa7e8df8d84aa12879b92a))
* **deps:** update web deps (patch) to v16.10.2 ([#152](https://github.com/rumankazi/runnerforge/issues/152)) ([7f42688](https://github.com/rumankazi/runnerforge/commit/7f426881b331e466764b62fc2a2819a5bbad16cc))
* **deps:** update web deps (patch) to v16.10.3 ([#161](https://github.com/rumankazi/runnerforge/issues/161)) ([71de05e](https://github.com/rumankazi/runnerforge/commit/71de05edbf2b17808503c8b582c5cba1e2629e82))

## [1.3.1](https://github.com/rumankazi/runnerforge/compare/web-v1.3.0...web-v1.3.1) (2026-06-11)


### Bug Fixes

* **deps:** update web deps (patch) to v16.10.1 ([#150](https://github.com/rumankazi/runnerforge/issues/150)) ([01e7858](https://github.com/rumankazi/runnerforge/commit/01e78584a1d2d8f789825861088388c2adc3ab5f))

## [1.3.0](https://github.com/rumankazi/runnerforge/compare/web-v1.2.0...web-v1.3.0) (2026-06-10)


### Features

* **deps:** update web deps (minor) to v16.10.0 ([#122](https://github.com/rumankazi/runnerforge/issues/122)) ([c17f0d1](https://github.com/rumankazi/runnerforge/commit/c17f0d13d77c5f61d72b47e26854d66e0eaf55b2))


### Bug Fixes

* **deps:** update web deps (patch) to v15.0.12 ([#121](https://github.com/rumankazi/runnerforge/issues/121)) ([c1b5575](https://github.com/rumankazi/runnerforge/commit/c1b557574087a508fb9542cf89b0b9b4785d4918))

## [1.2.0](https://github.com/rumankazi/runnerforge/compare/web-v1.1.1...web-v1.2.0) (2026-06-10)


### Features

* **infra:** add Cloud NAT router + gateway for runner VM egress ([#99](https://github.com/rumankazi/runnerforge/issues/99)) ([4390cf7](https://github.com/rumankazi/runnerforge/commit/4390cf704874e1978c51906cd6d7599585ebb9ce))

## [1.1.1](https://github.com/rumankazi/runnerforge/compare/web-v1.1.0...web-v1.1.1) (2026-06-10)


### Bug Fixes

* **deps:** update web deps (patch) to v16.2.9 ([#97](https://github.com/rumankazi/runnerforge/issues/97)) ([1c62681](https://github.com/rumankazi/runnerforge/commit/1c62681647fa6d8f2ae86f11f11362f6ca3df049))

## [1.1.0](https://github.com/rumankazi/runnerforge/compare/web-v1.0.3...web-v1.1.0) (2026-06-09)


### Features

* add ADR and split codeql ([#92](https://github.com/rumankazi/runnerforge/issues/92)) ([58fc22f](https://github.com/rumankazi/runnerforge/commit/58fc22f7586a0bc31ac538e07476bc629e1c22cc))

## [1.0.3](https://github.com/rumankazi/runnerforge/compare/web-v1.0.2...web-v1.0.3) (2026-06-07)


### Bug Fixes

* **deps:** update all patch dependencies ([#48](https://github.com/rumankazi/runnerforge/issues/48)) ([7f61133](https://github.com/rumankazi/runnerforge/commit/7f6113315142ae81d81157143b18020643e69a37))

## [1.0.2](https://github.com/rumankazi/runnerforge/compare/web-v1.0.1...web-v1.0.2) (2026-06-04)


### Bug Fixes

* **deps:** update dependency fumadocs-mdx to v15.0.10 ([#3](https://github.com/rumankazi/runnerforge/issues/3)) ([c08796f](https://github.com/rumankazi/runnerforge/commit/c08796fe6dd895d7ab4a87ebedab3201d8b140e4))

## [1.0.1](https://github.com/rumankazi/runnerforge/compare/web-v1.0.0...web-v1.0.1) (2026-06-03)


### Bug Fixes

* **deps:** update dependency fumadocs-ui to v16.9.3 ([#7](https://github.com/rumankazi/runnerforge/issues/7)) ([a51bf28](https://github.com/rumankazi/runnerforge/commit/a51bf28a8468645096f2f5e798b10475b4d3b6ac))

## 1.0.0 (2026-06-02)


### Bug Fixes

* **deps:** update dependency fumadocs-core to v16.9.3 ([#6](https://github.com/rumankazi/runnerforge/issues/6)) ([25d0b3d](https://github.com/rumankazi/runnerforge/commit/25d0b3d44a973f03e0236ad2b4c93c550e0c385b))
* **deps:** update nextjs monorepo to v16.2.7 ([#4](https://github.com/rumankazi/runnerforge/issues/4)) ([64ccc0d](https://github.com/rumankazi/runnerforge/commit/64ccc0d41fc1ad05acb73fb5a0e88f25bac3b1bc))
