"""The sender of chat5r_wave.c (from put() to the end of stream_out(), unchanged) on the PC, with a clock that runs on with every look at it
and a computer, an interrupt and a transmitter that can fail. Usage: fm_hang_test.py old|new (old: the last commit, new: the working copy)"""
import subprocess,sys,re
src=subprocess.run(['git','-C','fw-k1','show','HEAD:App/app/chat5r_wave.c'],capture_output=True,text=True,encoding='utf8').stdout if sys.argv[1]=='old' else open('fw-k1/App/app/chat5r_wave.c',encoding='utf8').read()
def cut(a,b): i=src.index(a); return src[i:src.index(b,i)]
new=sys.argv[1]=='new'
body=cut('#define TAPS 8u','_Static_assert(sizeof(c5r_wv_rx_t)')+cut('static struct {\n    const wave_t *w;','/* First the gain')+(cut('/* why a transfer','static uint32_t keyed_ms') if new else '')+(cut('#define STUCK_10MS','static bool set_rate') if new else '')+cut('static bool set_rate','static bool send(')+cut('#define DATA (C5R','/* What the main loop and')
body=re.sub(r'volatile uint32_t k;','uint32_t k;',body)
old_wait='&& !tx.done)\n        ;'
assert new or old_wait in body
body=body.replace(old_wait,'&& !tx.done)\n        look();')
pre=r'''
#include <stdint.h>
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "c5r_wave.h"
static int fault; enum{F_NONE,F_NODATA,F_NOIRQ,F_NOKEY,F_SLOW,F_STOPS};
static uint32_t clk,rxp,sent_f,looks; static uint8_t VCP_RxBuf[256];
#define VCP_RX_BUF_SIZE 256u
typedef struct{uint32_t CR1;}T; static T tim; 
static void look(void); static T*timp(void){look();return &tim;}
#define TIM3 (timp())
#define TIM_CR1_CEN 1u
static uint32_t rdptr(void){look();return rxp;}
#define VCP_RxBufPointer (*ptr())
static uint32_t *ptr(void){look();return &rxp;}
static uint32_t gC5R_ShiftDeadline, kicked; 
static uint32_t SCHEDULER_GetTick10ms(void){look();return clk/1000;}   /* clk: 10 us */
static uint32_t cycles_now(void){look();return clk*480u;}
static void C5R_Watch_Kick(void){kicked=clk;} static void C5R_Watch_Stop(void){} static void C5R_Watch_Start(void){}
static uint32_t pending; static void VCP_Send(const uint8_t*b,uint32_t n){ (void)b; pending+=239*n; sent_f+=n; }
#define FUNCTION_TRANSMIT 1
static int gCurrentFunction; static uint32_t ws[1024]; static uint8_t*PY25Q16_LentBuffer(void){return (uint8_t*)ws;}
static const char*num(const char*a,uint32_t*v){char*e; if(!a)return 0; *v=strtoul(a,&e,10); if(e==a)return 0; return *e==' '?e+1:e;}
static bool keyed; static bool key(const char*a,uint32_t p,uint32_t l,uint32_t x,uint32_t y,uint32_t z); static void unkey(void);
static void c5r_o_begin(const char*s){printf("%s",s);} static void c5r_o_str(const char*s){printf("%s",s);} static void c5r_o_num(uint32_t v){printf("%u",v);} static void c5r_o_end(void){printf(" ");}
'''
post=r'''
static uint32_t last,tk;
static void look(void){ static bool in; if(in)return; in=true; clk++; looks++;
  if(looks>200000000u){printf("HANGS\n");exit(1);}
  if(!wd_off&&clk-kicked>2000000u){printf("watchdog restarts the radio\n");exit(1);}
  if(pending && !(fault==F_NODATA&&sent_f>6) && !(fault==F_SLOW&&sent_f>6&&clk%400)){uint32_t n=pending<10?pending:10; while(n--){rxp=(rxp+1)%256;pending--;}}   /* 1 MB/s */
  if(tim.CR1 && fault!=F_NOIRQ && !(fault==F_STOPS&&tx.k>9000)){ tk+=96; while(tk>=1000){tk-=1000; if(tx.k>=tx.n+TAPS){tim.CR1=0;tx.done=true;break;} tx.k++;} }
  in=false; }
static bool key(const char*a,uint32_t p,uint32_t l,uint32_t x,uint32_t y,uint32_t z){clk+=l*100; keyed=fault!=F_NOKEY; return keyed;}
static void unkey(void){tim.CR1=0;keyed=false;}
int main(int c,char**v){char a[64]; fault=atoi(v[2]); snprintf(a,64,"3 9600 %s %s 350 0 0 0",v[1],v[3]); kicked=0; bool ok=stream_out(a); printf("%s after %.2f s, %s\n",ok?"OK":"ERR",clk/1e5,keyed||tim.CR1?"STILL KEYED":"not keyed"); return 0;}
'''
pre=pre.replace('static void C5R_Watch_Stop(void){} static void C5R_Watch_Start(void){}','static bool wd_off; static void C5R_Watch_Stop(void){wd_off=true;} static void C5R_Watch_Start(void){wd_off=false;}')
open('build/hang.c','w',encoding='utf8').write(pre+body+post)
e=f'build/hang-{sys.argv[1]}.exe'
q=subprocess.run(['gcc','-O0','-w','-DC5R_WV_PARITY=16','-Icore','-o',e,'build/hang.c','core/c5r_wave.c'],capture_output=True,text=True)
if q.returncode: print(q.stderr[:3000]); sys.exit(1)
for m in '2468':
    for f,name in enumerate(('no fault','computer stops','interrupt never runs','not keyed','computer too slow','interrupt stops midway')):
        for n in ('3','40'):
            try: o=subprocess.run([e,m,str(f),n],capture_output=True,text=True,timeout=8); t=o.stdout.strip() or f'exit {o.returncode}'
            except subprocess.TimeoutExpired: t='HANGS'
            print(m,'levels',n,'frames,',name+':',t,flush=True)
