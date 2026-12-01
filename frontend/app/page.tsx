"use client";

import React from "react";
import { PublicLayout } from "./components/PublicLayout";
import { HeroSection } from "./components/landing/HeroSection";
import { ProductOverviewSection } from "./components/landing/ProductOverviewSection";
import { HowItWorksSection } from "./components/landing/HowItWorksSection";
import { CapabilitiesSection } from "./components/landing/CapabilitiesSection";
import { ProductShowcaseSection } from "./components/landing/ProductShowcaseSection";
import { WhyKagazSection } from "./components/landing/WhyKagazSection";
import { FinalCtaSection } from "./components/landing/FinalCtaSection";

export default function HomePage() {
  return (
    <PublicLayout>
      <HeroSection />
      <ProductOverviewSection />
      <HowItWorksSection />
      <CapabilitiesSection />
      <ProductShowcaseSection />
      <WhyKagazSection />
      <FinalCtaSection />
    </PublicLayout>
  );
}
