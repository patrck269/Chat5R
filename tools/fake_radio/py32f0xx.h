/* The few registers the apps DATA TX and DATA RX use, for tools/fm_app_test.c. SPDX-License-Identifier: Apache-2.0 */
#pragma once
#include <stdint.h>
typedef volatile uint32_t reg;
typedef struct { reg CR1, CR2, PSC, ARR, EGR, SR, DIER; } tim_t;
typedef struct { reg BSRR, MODER; } gpio_t;
typedef struct { reg VTOR; } scb_t;
typedef struct { reg APBENR1, AHBENR; } rcc_t;
typedef struct { reg LOAD, VAL; } systick_t;
typedef struct { reg FRAME; } usb_t;
typedef struct { reg CR, DHR12R1, SWTRIGR; } dac_t;
typedef struct { reg CFGR3; } syscfg_t;
typedef struct { reg CCR, CPAR, CMAR, CNDTR; } dma_ch_t;
typedef struct { reg IFCR; } dma_t;
typedef struct { reg SQR3, SMPR3, CR2, SR, DR; } adc_t;
extern tim_t f_tim3;
extern gpio_t f_gpio[3];
extern scb_t f_scb;
extern rcc_t f_rcc;
extern dac_t f_dac;
extern syscfg_t f_syscfg;
extern dma_t f_dma;
extern adc_t f_adc;
extern int f_irq;
systick_t *f_systick(void);             /* these look at the time */
usb_t *f_usb(void);
dma_ch_t *f_dma_channel(void);
#define TIM3 (&f_tim3)
#define GPIOA (&f_gpio[0])
#define GPIOB (&f_gpio[1])
#define GPIOF (&f_gpio[2])
#define SCB (&f_scb)
#define RCC (&f_rcc)
#define SysTick (f_systick())
#define USBD (f_usb())
#define DAC1 (&f_dac)
#define SYSCFG (&f_syscfg)
#define DMA1_Channel1 (f_dma_channel())
#define DMA1 (&f_dma)
#define ADC1 (&f_adc)
enum { TIM3_IRQn = 16, SysTick_IRQn = -1 };
#define NVIC_EnableIRQ(x) (f_irq = 1)
#define NVIC_DisableIRQ(x) (f_irq = 0)
#define NVIC_SetPriority(a, b) ((void)0)
#define __NOP() ((void)0)
#define __DSB() ((void)0)
enum { RCC_APBENR1_TIM3EN = 1, RCC_APBENR1_DACEN = 2, RCC_AHBENR_DMAEN = 1, TIM_EGR_UG = 1, TIM_DIER_UIE = 1, TIM_CR1_CEN = 1, TIM_CR2_MMS_1 = 32,
       DMA_IFCR_CGIF1 = 1, ADC_CR2_EXTSEL = 7, ADC_CR2_EXTSEL_2 = 4, ADC_CR2_EXTTRIG = 8, ADC_CR2_DMA = 16,
       DMA_CCR_MINC = 1, DMA_CCR_CIRC = 2, DMA_CCR_PSIZE_0 = 4, DMA_CCR_MSIZE_0 = 8, DMA_CCR_PL_1 = 16, DMA_CCR_EN = 32 };
