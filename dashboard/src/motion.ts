import { useGSAP } from "@gsap/react";
import gsap from "gsap";
import { ScrollTrigger } from "gsap/ScrollTrigger";

gsap.registerPlugin(useGSAP, ScrollTrigger);
gsap.defaults({ ease: "expo.out", duration: 0.6 });

export const reducedMotion = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
export { gsap, ScrollTrigger, useGSAP };
